"""TMS-ATM Automated Report Generation and Cumulative Pattern Detection Engine.

Handles:
1. Daily transaction extraction and high-risk ATM rule processing.
2. Generating daily flagged transaction reports (Summary + Raw Unmodified Transactions).
3. Updating the persistent multi-day Alert Ledger (+1 alert per flagged day).
4. Generating Cumulative Investigation Reports (Entire transaction history for individuals >= threshold).
"""

from datetime import date, datetime, timedelta
import glob
import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple
import zoneinfo
import openpyxl
import pandas as pd

from app.config import settings
from app.services.alert_ledger import AlertLedger, alert_ledger
from app.services.data_provider import TransactionDataProvider, get_data_provider
from app.services.excel_io import to_xlsx_buffer
from app.services.s3_storage import s3_storage
from app.services.task1 import normalize_date_series, run_task1_tms_atm

logger = logging.getLogger(__name__)


class _BatchCachedProvider(TransactionDataProvider):
    """In-memory read-through cache over input_files during multi-day upload-batch execution."""

    def __init__(self, base_provider: TransactionDataProvider, card_key: str, input_dir: str):
        self.base_provider = base_provider
        self.card = card_key.lower().strip()
        self.input_dir = input_dir
        self._daily_cache: Dict[str, pd.DataFrame] = {}
        self._existing_loaded = False

    def set_day_df(self, date_str: str, df_day: pd.DataFrame) -> None:
        self._daily_cache[date_str] = df_day

    def _ensure_existing_loaded(self) -> None:
        if self._existing_loaded:
            return
        self._existing_loaded = True
        pattern = os.path.join(self.input_dir, f"{self.card}_*.xlsx")
        prefix = f"{self.card}_"
        for fpath in sorted(glob.glob(pattern)):
            basename = os.path.basename(fpath)
            if basename.lower().startswith(prefix) and basename.lower().endswith(".xlsx"):
                dt_part = basename[len(prefix):-5]
                if dt_part in self._daily_cache:
                    continue
                try:
                    df = pd.read_excel(fpath, dtype=str, engine="calamine")
                    df.columns = [str(c).strip() for c in df.columns]
                    self._daily_cache[dt_part] = df
                except Exception as exc:
                    logger.warning("Error preloading %s for batch cache: %s", fpath, exc)

    def get_daily_transactions(self, card_key: str, target_date: str) -> pd.DataFrame:
        if card_key.lower().strip() == self.card and target_date in self._daily_cache:
            return self._daily_cache[target_date]
        return self.base_provider.get_daily_transactions(card_key, target_date)

    def get_individual_history(self, card_key: str, account_number: str) -> pd.DataFrame:
        card = card_key.lower().strip()
        if card != self.card:
            return self.base_provider.get_individual_history(card_key, account_number)

        self._ensure_existing_loaded()
        acct_clean = str(account_number).strip()
        if card == "visa":
            acct_col = "spacct"
        elif card == "pinelabs":
            acct_col = "Wallet Number"
        elif card == "vegapay":
            acct_col = "Account Number"
        else:
            raise ValueError(f"Unknown card provider: {card_key}")

        frames = []
        for dt_key in sorted(self._daily_cache.keys()):
            df = self._daily_cache[dt_key]
            if acct_col in df.columns:
                mask = df[acct_col].fillna("").astype(str).str.strip() == acct_clean
                sub = df.loc[mask]
                if len(sub) > 0:
                    frames.append(sub)
        if frames:
            return pd.concat(frames, ignore_index=True)
        return self.base_provider.get_individual_history(card_key, account_number)

    def get_available_dates(self, card_key: str) -> List[str]:
        return self.base_provider.get_available_dates(card_key)


class TMSReportEngine:
    """Core reporting engine for Task 1: TMS-ATM High-Risk Transaction Monitoring."""

    def __init__(
        self,
        data_provider: Optional[TransactionDataProvider] = None,
        ledger: Optional[AlertLedger] = None,
        day_output_dir: Optional[str] = None,
        cumulative_output_dir: Optional[str] = None,
    ):
        self.data_provider = data_provider or get_data_provider()
        self.ledger = ledger or alert_ledger
        self.day_output_dir = day_output_dir or settings.DAY_OUTPUT_DIR
        self.cumulative_output_dir = cumulative_output_dir or settings.CUMULATIVE_OUTPUT_DIR
        self.meta_path = os.path.join(self.day_output_dir, "daily_reports_meta.json")

        os.makedirs(self.day_output_dir, exist_ok=True)
        os.makedirs(self.cumulative_output_dir, exist_ok=True)

    def _load_metadata(self) -> Dict[str, Any]:
        """Load report metadata cache from disk."""
        if not os.path.exists(self.meta_path):
            return {}
        try:
            with open(self.meta_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning("Could not read report metadata cache: %s", e)
            return {}

    def _save_metadata(self, data: Dict[str, Any]) -> None:
        """Persist report metadata cache to disk atomically."""
        tmp_path = f"{self.meta_path}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, self.meta_path)
        except Exception as e:
            logger.warning("Could not save report metadata cache: %s", e)
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def get_report_metadata(self, filename: str) -> Dict[str, Any]:
        """Fetch metadata for a generated daily report with lazy inspection & caching."""
        meta = self._load_metadata()
        if filename in meta:
            return meta[filename]

        file_path = os.path.join(self.day_output_dir, filename)
        if not os.path.exists(file_path):
            return {
                "filename": filename,
                "card": "UNKNOWN",
                "date": "",
                "flagged_individuals_count": 0,
                "flagged_transactions_count": 0,
                "total_usd_volume": 0.0,
                "is_clean": True,
                "alerts": [],
                "size_bytes": 0,
                "generated_at": "",
            }

        # Inspect Excel file directly
        parts = filename[:-5].split("_")
        card = parts[2].upper() if len(parts) >= 4 else "UNKNOWN"
        dt = parts[3] if len(parts) >= 4 else ""
        stat = os.stat(file_path)

        alerts: List[Dict[str, Any]] = []
        flagged_tx_count = 0
        try:
            wb = openpyxl.load_workbook(file_path, read_only=True)
            if "Alerts Summary" in wb.sheetnames:
                sheet = wb["Alerts Summary"]
                rows = list(sheet.iter_rows(values_only=True))
                if len(rows) > 1:
                    headers = [str(h) for h in rows[0]]
                    for row in rows[1:]:
                        row_dict = dict(zip(headers, row))
                        alerts.append({
                            "account_number": str(row_dict.get("Account Number", "")),
                            "individual_name": str(row_dict.get("Individual Name", "")),
                            "alert_date": str(row_dict.get("Alert Date", dt)),
                            "transaction_frequency": int(row_dict.get("Transaction Frequency", 0) or 0),
                            "total_usd_equivalent": float(row_dict.get("Total USD Equivalent", 0.0) or 0.0),
                            "alert_count": int(row_dict.get("Alert Count (+1)", 1) or 1),
                        })
            if "Flagged Transactions" in wb.sheetnames:
                tx_sheet = wb["Flagged Transactions"]
                tx_rows = list(tx_sheet.iter_rows(values_only=True))
                flagged_tx_count = max(0, len(tx_rows) - 1)
            wb.close()
        except Exception as exc:
            logger.warning("Error inspecting report %s: %s", filename, exc)

        flagged_indiv_count = len(alerts)
        total_usd = sum(a.get("total_usd_equivalent", 0.0) for a in alerts)

        info = {
            "filename": filename,
            "card": card,
            "date": dt,
            "flagged_individuals_count": flagged_indiv_count,
            "flagged_transactions_count": flagged_tx_count,
            "total_usd_volume": round(total_usd, 2),
            "is_clean": flagged_indiv_count == 0,
            "alerts": alerts,
            "size_bytes": stat.st_size,
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)),
        }
        meta[filename] = info
        self._save_metadata(meta)
        return info

    _clock_override: Optional[Tuple[str, str]] = None

    @staticmethod
    def _real_today(timezone_name: Optional[str] = None) -> date:
        """Return actual calendar today in configured timezone."""
        tz_name = timezone_name or settings.REPORT_TIMEZONE
        try:
            tz = zoneinfo.ZoneInfo(tz_name)
            return datetime.now(tz).date()
        except Exception:
            return datetime.now().date()

    @classmethod
    def get_current_date(cls, timezone_name: Optional[str] = None) -> str:
        """Return effective system 'current day' (YYYY-MM-DD).

        - Default: live present day in REPORT_TIMEZONE.
        - If simulated current date is configured (runtime override or CARDLYZE_SIMULATE_CURRENT_DATE):
          - With an anchor date (CARDLYZE_SIMULATE_ANCHOR_DATE), advances +1 day per real calendar day elapsed.
          - Without an anchor date, remains pinned to the configured simulated current date.
        """
        real_today = cls._real_today(timezone_name)
        if cls._clock_override is not None:
            sim_curr, sim_anchor = cls._clock_override
        else:
            sim_curr = (settings.SIMULATE_CURRENT_DATE or "").strip()
            sim_anchor = (settings.SIMULATE_ANCHOR_DATE or "").strip()

        if not sim_curr or sim_curr.lower() == "present":
            return real_today.strftime("%Y-%m-%d")

        sim_date = date.fromisoformat(sim_curr[:10])
        if sim_anchor:
            anchor_date = date.fromisoformat(sim_anchor[:10])
            elapsed_days = (real_today - anchor_date).days
            return (sim_date + timedelta(days=elapsed_days)).strftime("%Y-%m-%d")
        return sim_date.strftime("%Y-%m-%d")

    @classmethod
    def get_yesterday_date(cls, timezone_name: Optional[str] = None) -> str:
        """Compute previous day's calendar date string (YYYY-MM-DD) relative to system current day."""
        if (
            cls._clock_override is None
            and not (settings.SIMULATE_CURRENT_DATE or "").strip()
            and (settings.SIMULATE_DATE or "").strip()
        ):
            return settings.SIMULATE_DATE.strip()

        curr = date.fromisoformat(cls.get_current_date(timezone_name))
        return (curr - timedelta(days=1)).strftime("%Y-%m-%d")

    @classmethod
    def get_clock_status(cls, timezone_name: Optional[str] = None) -> Dict[str, Any]:
        """Return diagnostic status of the system clock (present vs simulated)."""
        real_today = cls._real_today(timezone_name).strftime("%Y-%m-%d")
        if cls._clock_override is not None:
            sim_curr, sim_anchor = cls._clock_override
        else:
            sim_curr = (settings.SIMULATE_CURRENT_DATE or "").strip()
            sim_anchor = (settings.SIMULATE_ANCHOR_DATE or "").strip()

        is_simulated = bool(sim_curr and sim_curr.lower() != "present")
        return {
            "mode": "simulated" if is_simulated else "present",
            "effective_current_date": cls.get_current_date(timezone_name),
            "target_yesterday_date": cls.get_yesterday_date(timezone_name),
            "real_today": real_today,
            "simulate_current_date": sim_curr if is_simulated else None,
            "simulate_anchor_date": sim_anchor if (is_simulated and sim_anchor) else None,
            "auto_advance": bool(is_simulated and sim_anchor),
        }

    @staticmethod
    def _persist_clock_to_env(sim_curr: str, sim_anchor: str) -> None:
        """Update CARDLYZE_SIMULATE_CURRENT_DATE and CARDLYZE_SIMULATE_ANCHOR_DATE in .env if present."""
        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env_path = os.path.join(repo_root, ".env")
        if not os.path.exists(env_path):
            return

        try:
            with open(env_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            updates = {
                "CARDLYZE_SIMULATE_CURRENT_DATE": sim_curr,
                "CARDLYZE_SIMULATE_ANCHOR_DATE": sim_anchor,
            }
            seen = set()
            new_lines = []
            for line in lines:
                stripped = line.strip()
                matched_key = None
                for key in updates:
                    if stripped.startswith(f"{key}=") or stripped.startswith(f"# {key}="):
                        matched_key = key
                        break
                if matched_key:
                    new_lines.append(f"{matched_key}={updates[matched_key]}\n")
                    seen.add(matched_key)
                else:
                    new_lines.append(line)

            for key, val in updates.items():
                if key not in seen:
                    new_lines.append(f"{key}={val}\n")

            with open(env_path, "w", encoding="utf-8") as f:
                f.writelines(new_lines)
        except Exception as exc:
            logger.warning("Could not persist clock settings to .env: %s", exc)

    @classmethod
    def set_clock_mode(
        cls,
        current_date: Optional[str] = None,
        auto_advance: bool = True,
        persist_env: bool = True,
        timezone_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Set virtual system current day (YYYY-MM-DD) or reset to live 'present' day."""
        clean = (current_date or "").strip()
        if not clean or clean.lower() == "present":
            cls._clock_override = ("", "")
            os.environ["CARDLYZE_SIMULATE_CURRENT_DATE"] = ""
            os.environ["CARDLYZE_SIMULATE_ANCHOR_DATE"] = ""
            if persist_env:
                cls._persist_clock_to_env("", "")
        else:
            parsed = date.fromisoformat(clean)
            sim_str = parsed.strftime("%Y-%m-%d")
            anchor_str = cls._real_today(timezone_name).strftime("%Y-%m-%d") if auto_advance else ""
            cls._clock_override = (sim_str, anchor_str)
            os.environ["CARDLYZE_SIMULATE_CURRENT_DATE"] = sim_str
            os.environ["CARDLYZE_SIMULATE_ANCHOR_DATE"] = anchor_str
            if persist_env:
                cls._persist_clock_to_env(sim_str, anchor_str)

        return cls.get_clock_status(timezone_name)

    def generate_daily_report(
        self,
        card_key: str,
        target_date: str,
        frequency_threshold: Optional[int] = None,
        usd_threshold: Optional[float] = None,
        cumulative_threshold: Optional[int] = None,
        data_provider: Optional[TransactionDataProvider] = None,
    ) -> Dict[str, Any]:
        """Execute daily detection rule for a card provider and generate output reports."""
        active_provider = data_provider or self.data_provider
        card = card_key.lower().strip()
        freq_thresh = (
            frequency_threshold
            if frequency_threshold is not None
            else settings.FREQUENCY_THRESHOLD
        )
        usd_thresh = (
            usd_threshold if usd_threshold is not None else settings.USD_THRESHOLD
        )
        cum_thresh = (
            cumulative_threshold
            if cumulative_threshold is not None
            else settings.CUMULATIVE_ALERT_THRESHOLD
        )

        logger.info("Executing daily report for %s on %s...", card, target_date)
        df_daily = active_provider.get_daily_transactions(card, target_date)

        result = run_task1_tms_atm(
            df=df_daily,
            card_key=card,
            target_date=target_date,
            frequency_threshold=freq_thresh,
            usd_threshold=usd_thresh,
        )

        alerts = result.get("alerts", [])
        flagged_df = result.get("flagged_transactions", pd.DataFrame())
        flagged_count = result.get("flagged_individuals_count", 0)

        # 1. Generate Daily Excel Report
        daily_filename = f"daily_report_{card}_{target_date}.xlsx"
        daily_filepath = os.path.join(self.day_output_dir, daily_filename)

        xlsx_kwargs = {
            "options": {
                "strings_to_formulas": False,
                "strings_to_urls": False,
                "strings_to_numbers": False,
            }
        }
        with pd.ExcelWriter(daily_filepath, engine="xlsxwriter", engine_kwargs=xlsx_kwargs) as writer:
            # Sheet 1: Alert Summary
            if alerts:
                summary_df = pd.DataFrame(alerts)
                # Ensure friendly column headers
                col_rename = {
                    "account_number": "Account Number",
                    "individual_name": "Individual Name",
                    "alert_date": "Alert Date",
                    "transaction_frequency": "Transaction Frequency",
                    "total_usd_equivalent": "Total USD Equivalent",
                    "alert_count": "Alert Count (+1)",
                }
                summary_df = summary_df.rename(columns=col_rename)
            else:
                summary_df = pd.DataFrame(columns=[
                    "Account Number",
                    "Individual Name",
                    "Alert Date",
                    "Transaction Frequency",
                    "Total USD Equivalent",
                    "Alert Count (+1)",
                ])

            summary_df.to_excel(writer, sheet_name="Alerts Summary", index=False)

            # Sheet 2: Unmodified Flagged Transactions
            if len(flagged_df) > 0:
                flagged_df.to_excel(writer, sheet_name="Flagged Transactions", index=False)
            else:
                pd.DataFrame(columns=df_daily.columns).to_excel(
                    writer, sheet_name="Flagged Transactions", index=False
                )

            # Sheet 3: Currency Notice (Non-USD Exclusion Alert)
            excluded_non_usd = result.get("excluded_non_usd_transactions", 0)
            notice_rows = [
                {
                    "Notice": "USD-Only Monitoring Rule (PineLabs & Vegapay)",
                    "Details": (
                        "For PineLabs and Vegapay, non-USD transactions (where Billing Currency is not USD) "
                        "are ignored completely and are not counted toward withdrawal limits or alerts."
                    ),
                },
                {
                    "Notice": "VISA Handling",
                    "Details": "VISA files already provide a converted USD amount (spmusa), so all VISA ATM withdrawals are checked.",
                },
                {
                    "Notice": "Non-USD Transactions Skipped in This Run",
                    "Details": str(excluded_non_usd) if card in ("pinelabs", "vegapay") else "N/A (VISA uses converted USD)",
                },
            ]
            pd.DataFrame(notice_rows).to_excel(writer, sheet_name="Currency Notice", index=False)

        # 2. Update Alert Ledger
        breached_accounts = self.ledger.record_daily_alerts(
            card_key=card,
            target_date=target_date,
            alerts=alerts,
            threshold=cum_thresh,
        )

        # 3. Generate Cumulative Reports for any accounts hitting threshold
        cumulative_reports_created: List[Dict[str, Any]] = []
        for account_info in breached_accounts:
            acct = account_info["account_number"]
            cum_path, cum_file = self.generate_cumulative_report(
                card_key=card,
                account_number=acct,
                target_date=target_date,
                account_info=account_info,
                data_provider=active_provider,
            )
            cumulative_reports_created.append({
                "account_number": acct,
                "individual_name": account_info.get("individual_name", ""),
                "cumulative_alerts": account_info.get("cumulative_alerts", 0),
                "consecutive_streak": account_info.get("consecutive_streak", 0),
                "max_consecutive_streak": account_info.get("max_consecutive_streak", 0),
                "report_filename": cum_file,
                "report_filepath": cum_path,
            })

        # 4. Save metadata cache for fast status retrieval & UI preview
        stat = os.stat(daily_filepath)
        total_usd = sum(float(a.get("total_usd_equivalent", 0.0) or 0.0) for a in alerts)
        meta = self._load_metadata()
        meta[daily_filename] = {
            "filename": daily_filename,
            "card": card.upper(),
            "date": target_date,
            "flagged_individuals_count": flagged_count,
            "flagged_transactions_count": len(flagged_df),
            "total_usd_volume": round(total_usd, 2),
            "is_clean": flagged_count == 0,
            "alerts": alerts,
            "size_bytes": stat.st_size,
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)),
        }
        self._save_metadata(meta)

        # 5. Cloud S3 Archival (if STORAGE_BACKEND="s3")
        s3_report_uri = None
        if s3_storage.is_enabled:
            s3_report_uri = s3_storage.upload_daily_report(
                local_path=daily_filepath,
                card=card,
                date_str=target_date,
                is_clean=(flagged_count == 0),
            )
            s3_storage.sync_ledger_to_s3(self.ledger.ledger_path)

        return {
            "card_key": card,
            "target_date": target_date,
            "total_transactions": len(df_daily),
            "total_atm_transactions": result.get("total_atm_transactions", 0),
            "flagged_individuals_count": flagged_count,
            "flagged_transactions_count": len(flagged_df),
            "total_usd_volume": round(total_usd, 2),
            "is_clean": flagged_count == 0,
            "daily_report_filename": daily_filename,
            "daily_report_filepath": daily_filepath,
            "s3_uri": s3_report_uri,
            "alerts": alerts,
            "cumulative_breached_count": len(cumulative_reports_created),
            "cumulative_reports": cumulative_reports_created,
        }

    def generate_cumulative_report(
        self,
        card_key: str,
        account_number: str,
        target_date: str,
        account_info: Optional[Dict[str, Any]] = None,
        data_provider: Optional[TransactionDataProvider] = None,
    ) -> (str, str):
        """Fetch entire transaction history and generate Cumulative Investigation Report."""
        active_provider = data_provider or self.data_provider
        card = card_key.lower().strip()
        acct = str(account_number).strip()

        logger.info("Generating cumulative report for %s account %s...", card, acct)
        df_history = active_provider.get_individual_history(card, acct)

        cum_filename = f"cumulative_{card}_{acct}_{target_date}.xlsx"
        cum_filepath = os.path.join(self.cumulative_output_dir, cum_filename)

        xlsx_kwargs = {
            "options": {
                "strings_to_formulas": False,
                "strings_to_urls": False,
                "strings_to_numbers": False,
            }
        }
        with pd.ExcelWriter(cum_filepath, engine="xlsxwriter", engine_kwargs=xlsx_kwargs) as writer:
            # Sheet 1: Dossier Overview (Plain-English Summary)
            info = account_info or {}
            flagged_dates_str = ", ".join(info.get("flagged_dates", [target_date]))
            total_days_flagged = info.get("cumulative_alerts", 0)
            longest_streak = info.get("max_consecutive_streak", 0)
            thresh_days = settings.CUMULATIVE_ALERT_THRESHOLD
            meta_rows = [
                {"Field": "Card Provider", "Value": card.upper()},
                {"Field": "Account / Wallet Number", "Value": acct},
                {"Field": "Cardholder Name / Card ID", "Value": info.get("individual_name", "") or "N/A"},
                {
                    "Field": "Why This Report Was Created",
                    "Value": (
                        f"Flagged on {thresh_days}+ days in a row for making more than 3 ATM cash withdrawals "
                        f"totaling over $1,500 USD in a single day."
                    ),
                },
                {"Field": "Total Days Flagged", "Value": total_days_flagged},
                {"Field": "Longest Back-to-Back Streak", "Value": f"{longest_streak} day(s) in a row"},
                {"Field": "Dates Flagged", "Value": flagged_dates_str},
                {"Field": "Report Date", "Value": target_date},
                {"Field": "Total Transactions in History", "Value": len(df_history)},
                {
                    "Field": "Currency Notice",
                    "Value": (
                        "For PineLabs and Vegapay, only US Dollar (USD) transactions are checked for alerts. "
                        "Non-USD transactions are skipped."
                    ),
                },
                {"Field": "Report Created On", "Value": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
            ]
            meta_df = pd.DataFrame(meta_rows)
            meta_df.to_excel(writer, sheet_name="Dossier Overview", index=False)

            # Daily Alert History Table
            history_rows = info.get("daily_history", [])
            if history_rows:
                pd.DataFrame(history_rows).to_excel(
                    writer, sheet_name="Alert Milestones", index=False
                )

            # Sheet 2: Entire Transaction History (Unmodified)
            if len(df_history) > 0:
                df_history.to_excel(writer, sheet_name="Full Transaction History", index=False)
            else:
                pd.DataFrame().to_excel(writer, sheet_name="Full Transaction History", index=False)

        # Mark in ledger
        self.ledger.mark_cumulative_report_generated(
            card_key=card,
            account_number=acct,
            report_filename=cum_filename,
            target_date=target_date,
        )

        # Upload cumulative report to S3 (if enabled)
        if s3_storage.is_enabled:
            s3_storage.upload_cumulative_report(cum_filepath, card, acct)

        return cum_filepath, cum_filename

    def get_report_details(self, filename: str) -> Dict[str, Any]:
        """Load report details including summary alerts and sample flagged transactions for UI preview."""
        safe_name = os.path.basename(filename)
        file_path = os.path.join(self.day_output_dir, safe_name)
        if not os.path.exists(file_path):
            return {"error": "Report not found", "filename": safe_name}

        meta = self.get_report_metadata(safe_name)
        tx_sample: List[Dict[str, Any]] = []
        try:
            wb = openpyxl.load_workbook(file_path, read_only=True)
            if "Flagged Transactions" in wb.sheetnames:
                sheet = wb["Flagged Transactions"]
                rows = list(sheet.iter_rows(values_only=True))
                if len(rows) > 1:
                    headers = [str(h) for h in rows[0]]
                    for row in rows[1:51]:
                        tx_sample.append({h: str(v) if v is not None else "" for h, v in zip(headers, row)})
            wb.close()
        except Exception as exc:
            logger.warning("Error reading transaction sample from %s: %s", safe_name, exc)

        return {
            "filename": safe_name,
            "card": meta.get("card", "UNKNOWN"),
            "date": meta.get("date", ""),
            "flagged_individuals_count": meta.get("flagged_individuals_count", 0),
            "flagged_transactions_count": meta.get("flagged_transactions_count", 0),
            "total_usd_volume": meta.get("total_usd_volume", 0.0),
            "is_clean": meta.get("is_clean", True),
            "alerts": meta.get("alerts", []),
            "transactions_sample": tx_sample,
            "size_bytes": meta.get("size_bytes", 0),
            "generated_at": meta.get("generated_at", ""),
        }

    def run_daily_batch(
        self,
        target_date: Optional[str] = None,
        cards: Optional[List[str]] = None,
        data_provider: Optional[TransactionDataProvider] = None,
        skip_missing_inputs: bool = False,
    ) -> Dict[str, Any]:
        """Execute automated batch for yesterday or specified target date across all cards."""
        date_str = target_date or self.get_yesterday_date()
        target_cards = cards or ["visa", "pinelabs", "vegapay"]
        is_file_mode = settings.DATA_SOURCE_PROVIDER.lower().strip() == "file"
        input_dir = getattr(self.data_provider, "input_files_dir", None) or settings.INPUT_FILES_DIR

        logger.info(
            "=== Starting TMS-ATM Batch Run (Current Day: %s -> Target Date: %s) ===",
            self.get_current_date(),
            date_str,
        )
        t0 = datetime.now()

        card_results = {}
        skipped_cards: List[str] = []
        total_flagged = 0
        total_cumulative = 0

        for card in target_cards:
            if skip_missing_inputs and is_file_mode and data_provider is None:
                input_fpath = os.path.join(input_dir, f"{card}_{date_str}.xlsx")
                if not os.path.exists(input_fpath):
                    logger.info(
                        "Batch skip: No input file found for %s on %s (%s).",
                        card,
                        date_str,
                        input_fpath,
                    )
                    skipped_cards.append(card)
                    continue

            res = self.generate_daily_report(
                card_key=card,
                target_date=date_str,
                data_provider=data_provider,
            )
            card_results[card] = res
            total_flagged += res.get("flagged_individuals_count", 0)
            total_cumulative += res.get("cumulative_breached_count", 0)

        t1 = datetime.now()
        duration_sec = (t1 - t0).total_seconds()

        logger.info(
            "=== Batch Run Completed in %.2fs: %d flagged individuals, %d cumulative dossiers (skipped: %s) ===",
            duration_sec,
            total_flagged,
            total_cumulative,
            skipped_cards or "none",
        )

        return {
            "status": "success",
            "effective_current_date": self.get_current_date(),
            "target_date": date_str,
            "execution_timestamp": t1.isoformat(),
            "duration_seconds": round(duration_sec, 2),
            "total_flagged_individuals": total_flagged,
            "total_cumulative_reports": total_cumulative,
            "skipped_cards": skipped_cards,
            "cards": card_results,
        }

    def run_upload_batch(
        self,
        card_key: str,
        df: pd.DataFrame,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Split an uploaded monthly/date-range DataFrame by Transaction Date, persist daily inputs,
        and execute daily batch monitoring in chronological order.
        """
        card = card_key.lower().strip()
        if card == "visa":
            date_col = "spdate"
        elif card in ("pinelabs", "vegapay"):
            date_col = "Transaction Date"
        else:
            raise ValueError(f"Unknown card key: {card_key}")

        if date_col not in df.columns:
            raise ValueError(
                f"Missing required Transaction Date column '{date_col}' for card '{card}'."
            )

        t0 = datetime.now()
        input_dir = getattr(self.data_provider, "input_files_dir", None) or settings.INPUT_FILES_DIR
        os.makedirs(input_dir, exist_ok=True)

        norm_dates = normalize_date_series(df[date_col], card)
        valid_mask = norm_dates != ""
        skipped_invalid = int((~valid_mask).sum())

        if from_date:
            valid_mask = valid_mask & (norm_dates >= from_date)
        if to_date:
            valid_mask = valid_mask & (norm_dates <= to_date)

        df_valid = df.loc[valid_mask]
        dates_valid = norm_dates.loc[valid_mask]

        unique_dates = sorted(d for d in dates_valid.unique() if d)
        if not unique_dates:
            duration_sec = (datetime.now() - t0).total_seconds()
            return {
                "status": "success",
                "card_key": card,
                "dates_processed": [],
                "total_dates_processed": 0,
                "total_rows_ingested": 0,
                "skipped_invalid_date_rows": skipped_invalid,
                "total_flagged_individuals": 0,
                "unique_flagged_accounts": 0,
                "total_flagged_transactions": 0,
                "total_usd_volume": 0.0,
                "total_cumulative_reports": 0,
                "cumulative_reports": [],
                "daily_results": [],
                "duration_seconds": round(duration_sec, 2),
            }

        # Group indices by normalized date without altering original DataFrame columns
        grouped_indices = df_valid.groupby(dates_valid, sort=True).groups
        batch_provider = _BatchCachedProvider(self.data_provider, card, input_dir)

        processed_dates: List[str] = []
        daily_results: List[Dict[str, Any]] = []
        all_cumulative_reports: List[Dict[str, Any]] = []
        unique_flagged_set = set()
        total_rows_ingested = 0
        total_flagged_indiv = 0
        total_flagged_tx = 0
        total_usd_volume = 0.0

        for date_str in unique_dates:
            idx_list = grouped_indices[date_str]
            df_day = df_valid.loc[idx_list]
            total_rows_ingested += len(df_day)
            batch_provider.set_day_df(date_str, df_day)

            # Atomically replace {card}_{YYYY-MM-DD}.xlsx for this date while preserving other dates/months
            target_path = os.path.join(input_dir, f"{card}_{date_str}.xlsx")
            tmp_path = f"{target_path}.tmp"
            xlsx_buf = to_xlsx_buffer(df_day)
            try:
                with open(tmp_path, "wb") as f:
                    f.write(xlsx_buf.getvalue())
                os.replace(tmp_path, target_path)
            except Exception:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise

            batch_res = self.run_daily_batch(
                target_date=date_str,
                cards=[card],
                data_provider=batch_provider,
            )
            card_res = batch_res.get("cards", {}).get(card, {})

            processed_dates.append(date_str)
            flagged_indiv = int(card_res.get("flagged_individuals_count", 0) or 0)
            flagged_tx = int(card_res.get("flagged_transactions_count", 0) or 0)
            usd_vol = float(card_res.get("total_usd_volume", 0.0) or 0.0)
            cum_reports = card_res.get("cumulative_reports", []) or []

            total_flagged_indiv += flagged_indiv
            total_flagged_tx += flagged_tx
            total_usd_volume += usd_vol
            all_cumulative_reports.extend(cum_reports)

            for alert in card_res.get("alerts", []) or []:
                acct = str(alert.get("account_number", "")).strip()
                if acct:
                    unique_flagged_set.add(acct)

            daily_results.append({
                "date": date_str,
                "rows_ingested": len(df_day),
                "total_atm_transactions": card_res.get("total_atm_transactions", 0),
                "flagged_individuals_count": flagged_indiv,
                "flagged_transactions_count": flagged_tx,
                "total_usd_volume": round(usd_vol, 2),
                "is_clean": card_res.get("is_clean", True),
                "daily_report_filename": card_res.get("daily_report_filename", ""),
                "cumulative_breached_count": len(cum_reports),
            })

        t1 = datetime.now()
        duration_sec = (t1 - t0).total_seconds()

        return {
            "status": "success",
            "card_key": card,
            "dates_processed": processed_dates,
            "total_dates_processed": len(processed_dates),
            "total_rows_ingested": total_rows_ingested,
            "skipped_invalid_date_rows": skipped_invalid,
            "total_flagged_individuals": total_flagged_indiv,
            "unique_flagged_accounts": len(unique_flagged_set),
            "total_flagged_transactions": total_flagged_tx,
            "total_usd_volume": round(total_usd_volume, 2),
            "total_cumulative_reports": len(all_cumulative_reports),
            "cumulative_reports": all_cumulative_reports,
            "daily_results": daily_results,
            "duration_seconds": round(duration_sec, 2),
        }


# Singleton engine instance
report_engine = TMSReportEngine()

