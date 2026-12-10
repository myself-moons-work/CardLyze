"""Persistent Alert Ledger for tracking multi-day high-risk pattern accumulation."""

from datetime import date
import json
import logging
import os
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings

logger = logging.getLogger(__name__)


def compute_consecutive_streaks(flagged_dates: List[str]) -> Tuple[int, int]:
    """Compute (consecutive_streak, max_consecutive_streak) from ISO YYYY-MM-DD date strings.

    Uses datetime.date.fromisoformat so month/year boundaries (e.g. 2026-11-30 -> 2026-12-01)
    are evaluated accurately as 1-day back-to-back differences.
    """
    parsed_dates: List[date] = []
    for d_str in flagged_dates or []:
        try:
            parsed_dates.append(date.fromisoformat(str(d_str).strip()[:10]))
        except ValueError:
            continue

    if not parsed_dates:
        return 0, 0

    unique_sorted = sorted(set(parsed_dates))
    max_streak = 1
    current_streak = 1

    for idx in range(1, len(unique_sorted)):
        if (unique_sorted[idx] - unique_sorted[idx - 1]).days == 1:
            current_streak += 1
            if current_streak > max_streak:
                max_streak = current_streak
        else:
            current_streak = 1

    return current_streak, max_streak


class AlertLedger:
    """Manages persistent tracking of flagged individuals across calendar dates."""

    def __init__(self, ledger_path: Optional[str] = None):
        self.ledger_path = ledger_path or settings.ALERT_LEDGER_PATH
        os.makedirs(os.path.dirname(os.path.abspath(self.ledger_path)), exist_ok=True)

    def load(self) -> Dict[str, Any]:
        """Load ledger state from JSON file."""
        if not os.path.exists(self.ledger_path):
            return {}
        try:
            with open(self.ledger_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error("Failed to load alert ledger from %s: %s", self.ledger_path, e)
            return {}

    def save(self, data: Dict[str, Any]) -> None:
        """Atomically persist ledger state to JSON file."""
        tmp_path = f"{self.ledger_path}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            # Atomic replace
            os.replace(tmp_path, self.ledger_path)
        except Exception as e:
            logger.error("Failed to save alert ledger to %s: %s", self.ledger_path, e)
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def record_daily_alerts(
        self,
        card_key: str,
        target_date: str,
        alerts: List[Dict[str, Any]],
        threshold: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Record daily alerts into ledger idempotently and return accounts breaching threshold.

        Returns a list of account dicts that have >= threshold alerts and need a cumulative report.
        """
        card = card_key.lower().strip()
        thresh = threshold if threshold is not None else settings.CUMULATIVE_ALERT_THRESHOLD
        ledger = self.load()
        breached_accounts: List[Dict[str, Any]] = []

        for alert in alerts:
            acct = str(alert.get("account_number", "")).strip()
            if not acct:
                continue

            ledger_key = f"{card}:{acct}"
            name = alert.get("individual_name", "")
            freq = alert.get("transaction_frequency", 0)
            usd = alert.get("total_usd_equivalent", 0.0)

            is_new_date = False
            if ledger_key not in ledger:
                is_new_date = True
                ledger[ledger_key] = {
                    "card_key": card,
                    "account_number": acct,
                    "individual_name": name,
                    "flagged_dates": [target_date],
                    "cumulative_alerts": 1,
                    "consecutive_streak": 1,
                    "max_consecutive_streak": 1,
                    "last_flagged_date": target_date,
                    "daily_history": [
                        {
                            "date": target_date,
                            "frequency": freq,
                            "total_usd_equivalent": usd,
                        }
                    ],
                    "cumulative_report_generated": False,
                    "cumulative_report_file": None,
                    "last_cumulative_report_date": None,
                }
            else:
                entry = ledger[ledger_key]
                if name and not entry.get("individual_name"):
                    entry["individual_name"] = name

                # Idempotency check: only append if date not already recorded
                if target_date not in entry["flagged_dates"]:
                    is_new_date = True
                    entry["flagged_dates"].append(target_date)
                    entry["flagged_dates"].sort()
                    entry["cumulative_alerts"] = len(entry["flagged_dates"])
                    entry["last_flagged_date"] = entry["flagged_dates"][-1]
                    history = entry.setdefault("daily_history", [])
                    history.append({
                        "date": target_date,
                        "frequency": freq,
                        "total_usd_equivalent": usd,
                    })
                    history.sort(key=lambda h: h.get("date", ""))

            entry = ledger[ledger_key]
            current_streak, max_streak = compute_consecutive_streaks(entry.get("flagged_dates", []))
            entry["consecutive_streak"] = current_streak
            entry["max_consecutive_streak"] = max_streak

            # Trigger cumulative dossier only when consecutive back-to-back streak >= threshold
            if max_streak >= thresh:
                last_rep_date = entry.get("last_cumulative_report_date")
                if not entry.get("cumulative_report_generated") or (is_new_date and last_rep_date != target_date):
                    breached_accounts.append(entry)

        self.save(ledger)
        return breached_accounts

    def mark_cumulative_report_generated(
        self,
        card_key: str,
        account_number: str,
        report_filename: str,
        target_date: str,
    ) -> None:
        """Mark that a cumulative report has been generated for this account."""
        card = card_key.lower().strip()
        acct = str(account_number).strip()
        ledger_key = f"{card}:{acct}"
        ledger = self.load()

        if ledger_key in ledger:
            ledger[ledger_key]["cumulative_report_generated"] = True
            ledger[ledger_key]["cumulative_report_file"] = report_filename
            ledger[ledger_key]["last_cumulative_report_date"] = target_date
            self.save(ledger)

    def get_ledger_summary(self) -> Dict[str, Any]:
        """Return high-level summary statistics of the alert ledger."""
        ledger = self.load()
        thresh = settings.CUMULATIVE_ALERT_THRESHOLD
        total_accounts = len(ledger)

        enriched_accounts: List[Dict[str, Any]] = []
        for entry in ledger.values():
            acct_copy = dict(entry)
            current_streak, max_streak = compute_consecutive_streaks(acct_copy.get("flagged_dates", []))
            acct_copy["consecutive_streak"] = current_streak
            acct_copy["max_consecutive_streak"] = max_streak
            enriched_accounts.append(acct_copy)

        cumulative_breached = [
            e for e in enriched_accounts if e.get("max_consecutive_streak", 0) >= thresh
        ]

        # Sort accounts by max_consecutive_streak, cumulative_alerts, last_flagged_date descending
        sorted_accounts = sorted(
            enriched_accounts,
            key=lambda x: (
                x.get("max_consecutive_streak", 0),
                x.get("cumulative_alerts", 0),
                x.get("last_flagged_date", ""),
            ),
            reverse=True,
        )

        return {
            "total_tracked_accounts": total_accounts,
            "threshold": thresh,
            "cumulative_breached_count": len(cumulative_breached),
            "top_flagged_accounts": sorted_accounts,
        }


# Singleton instance
alert_ledger = AlertLedger()

