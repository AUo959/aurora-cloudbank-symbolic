"""
Drift Detection System

Implements statistical and ML-based drift detection for agent behavior monitoring.
Detects deviations from baseline patterns using multiple algorithms.
"""

import json
import logging
import threading
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Any
import statistics
from src.utils.persist_redact import redact_for_persistence
from src.utils.schema_migrations import get_registry

from src.utils.atomic_io import atomic_write_json, append_jsonl

from src.core.logging_security import safe_str

logger = logging.getLogger(__name__)


class DriftLevel(Enum):
    """Severity level of detected drift"""
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class DriftMethod(Enum):
    """Method used to detect drift"""
    Z_SCORE = "z_score"
    MOVING_AVERAGE = "moving_average"
    THRESHOLD = "threshold"
    PATTERN_CHANGE = "pattern_change"


@dataclass
class DriftAlert:
    """Alert generated when drift is detected"""
    timestamp: str
    agent_id: str
    metric_name: str
    level: DriftLevel
    method: DriftMethod
    current_value: float
    baseline_value: float
    deviation: float
    description: str
    context_tag: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization"""
        data = asdict(self)
        data['level'] = self.level.value
        data['method'] = self.method.value
        return data


@dataclass
class BaselineMetrics:
    """Baseline behavior metrics for an agent"""
    agent_id: str
    metric_name: str
    mean: float
    std_dev: float
    min_value: float
    max_value: float
    sample_count: int
    last_updated: str
    moving_average: float = 0.0
    moving_window: List[float] = field(default_factory=list)


class DriftDetector:
    """
    Drift Detection System for Agent Behavior
    
    Monitors agent behavior metrics and detects deviations from baseline patterns
    using multiple statistical methods.
    
    Features:
    - Z-score based drift detection
    - Moving average trend analysis
    - Threshold-based alerting
    - Configurable sensitivity levels
    - Multi-level alert generation
    """
    
    def __init__(
        self,
        z_score_threshold: float = 3.0,
        moving_avg_window: int = 10,
        info_threshold: float = 0.2,
        warning_threshold: float = 0.5,
        critical_threshold: float = 0.8,
        alerts_path: Optional[Path] = None,
        retention_hours: int = 168,
    ):
        """
        Initialize drift detector

        Args:
            z_score_threshold: Standard deviations for z-score alerts (default: 3.0)
            moving_avg_window: Window size for moving average (default: 10)
            info_threshold: Relative change threshold for info alerts (default: 0.2 = 20%)
            warning_threshold: Relative change threshold for warning alerts (default: 0.5 = 50%)
            critical_threshold: Relative change threshold for critical alerts (default: 0.8 = 80%)
            alerts_path: Append-only JSONL path for persisted alerts
            retention_hours: Retain in-memory alerts for this many hours (default: 168 = 7 days)
        """
        self.z_score_threshold = z_score_threshold
        self.moving_avg_window = moving_avg_window
        self.info_threshold = info_threshold
        self.warning_threshold = warning_threshold
        self.critical_threshold = critical_threshold
        self.alerts_path = alerts_path
        self.retention_hours = retention_hours

        self._write_lock = threading.Lock()

        # Storage for baselines and alerts
        self.baselines: Dict[str, BaselineMetrics] = {}
        # Runtime observation windows, kept apart from calibrated baselines so
        # detection never mutates (or exports) baseline state. See issue #567.
        self._observation_windows: Dict[str, List[float]] = {}
        self.alerts: List[DriftAlert] = []
        self._load_alerts()

        logger.info("Drift detector initialized with z_threshold=%.1f", z_score_threshold)
    
    def establish_baseline(
        self,
        agent_id: str,
        metric_name: str,
        values: List[float]
    ) -> BaselineMetrics:
        """
        Establish baseline metrics from historical data
        
        Args:
            agent_id: Identifier for the agent
            metric_name: Name of the metric
            values: Historical values to establish baseline
        
        Returns:
            BaselineMetrics object
        """
        if not values:
            raise ValueError("Cannot establish baseline with empty values")
        
        mean = statistics.mean(values)
        std_dev = statistics.stdev(values) if len(values) > 1 else 0.0
        
        baseline = BaselineMetrics(
            agent_id=agent_id,
            metric_name=metric_name,
            mean=mean,
            std_dev=std_dev,
            min_value=min(values),
            max_value=max(values),
            sample_count=len(values),
            last_updated=datetime.now(timezone.utc).isoformat(),
            moving_average=mean,
            moving_window=list(values[-self.moving_avg_window:])
        )
        
        key = f"{agent_id}:{metric_name}"
        self.baselines[key] = baseline
        self._observation_windows.pop(key, None)
        
        logger.info(
            "Baseline established for %s:%s - mean=%.2f, std=%.2f",
            safe_str(agent_id), safe_str(metric_name), mean, std_dev
        )
        
        return baseline
    
    def detect_drift(
        self,
        agent_id: str,
        metric_name: str,
        current_value: float,
        context_tag: Optional[str] = None
    ) -> Optional[DriftAlert]:
        """
        Detect drift in agent behavior metric
        
        Args:
            agent_id: Identifier for the agent
            metric_name: Name of the metric
            current_value: Current metric value
            context_tag: DLP context tag for tracking
        
        Returns:
            DriftAlert if drift detected, None otherwise
        """
        key = f"{agent_id}:{metric_name}"
        
        if key not in self.baselines:
            logger.warning("No baseline for %s:%s - cannot detect drift", safe_str(agent_id), safe_str(metric_name))
            return None
        
        baseline = self.baselines[key]
        
        # Update the runtime observation window, never the stored baseline (#567)
        window = self._observe(key, baseline, current_value)
        moving_average = statistics.mean(window)
        
        # Check for drift using multiple methods
        alert = None
        
        # Method 1: Z-score detection
        if baseline.std_dev > 0:
            z_score = abs((current_value - baseline.mean) / baseline.std_dev)
            if z_score > self.z_score_threshold:
                alert = self._create_alert(
                    agent_id, metric_name, current_value, baseline,
                    DriftLevel.CRITICAL, DriftMethod.Z_SCORE,
                    f"Z-score of {z_score:.2f} exceeds threshold of {self.z_score_threshold}",
                    context_tag
                )
        
        # Method 2: Relative change from baseline
        if alert is None and baseline.mean != 0:
            relative_change = abs((current_value - baseline.mean) / baseline.mean)
            
            if relative_change > self.critical_threshold:
                level = DriftLevel.CRITICAL
            elif relative_change > self.warning_threshold:
                level = DriftLevel.WARNING
            elif relative_change > self.info_threshold:
                level = DriftLevel.INFO
            else:
                level = None
            
            if level:
                alert = self._create_alert(
                    agent_id, metric_name, current_value, baseline,
                    level, DriftMethod.THRESHOLD,
                    f"Relative change of {relative_change*100:.1f}% from baseline",
                    context_tag
                )
        
        # Method 3: Moving average deviation
        if alert is None and len(window) >= 3:
            ma_deviation = abs(current_value - moving_average) / moving_average if moving_average != 0 else 0
            
            if ma_deviation > self.warning_threshold:
                alert = self._create_alert(
                    agent_id, metric_name, current_value, baseline,
                    DriftLevel.WARNING, DriftMethod.MOVING_AVERAGE,
                    f"Deviation from moving average: {ma_deviation*100:.1f}%",
                    context_tag
                )
        
        if alert:
            self._persist_alert(alert)
            self.alerts.append(alert)
            logger.warning(
                "Drift detected: %s:%s [%s] - current=%.2f, baseline=%.2f",
                safe_str(agent_id), safe_str(metric_name), alert.level.value, current_value, baseline.mean
            )
        
        return alert
    
    def _observe(self, key: str, baseline: BaselineMetrics, current_value: float) -> List[float]:
        """Append a value to the runtime window for ``key`` (seeded from the baseline) and return it."""
        window = self._observation_windows.get(key)
        if window is None:
            window = list(baseline.moving_window)
            self._observation_windows[key] = window
        window.append(current_value)
        del window[: max(0, len(window) - self.moving_avg_window)]
        return window

    def get_observation_window(self, agent_id: str, metric_name: str) -> List[float]:
        """Return a copy of the runtime moving-average window for an agent metric."""
        key = f"{agent_id}:{metric_name}"
        window = self._observation_windows.get(key)
        if window is None and key in self.baselines:
            window = self.baselines[key].moving_window
        return list(window or [])

    def _create_alert(
        self,
        agent_id: str,
        metric_name: str,
        current_value: float,
        baseline: BaselineMetrics,
        level: DriftLevel,
        method: DriftMethod,
        description: str,
        context_tag: Optional[str]
    ) -> DriftAlert:
        """Create a drift alert"""
        # Use epsilon for near-zero baselines to avoid inflated deviations
        epsilon = 1e-10
        if abs(baseline.mean) < epsilon:
            deviation = abs(current_value - baseline.mean)
        else:
            deviation = abs(current_value - baseline.mean) / baseline.mean
        
        return DriftAlert(
            timestamp=datetime.now(timezone.utc).isoformat(),
            agent_id=agent_id,
            metric_name=metric_name,
            level=level,
            method=method,
            current_value=current_value,
            baseline_value=baseline.mean,
            deviation=deviation,
            description=description,
            context_tag=context_tag,
            metadata={
                'std_dev': baseline.std_dev,
                'moving_average': baseline.moving_average,
                'sample_count': baseline.sample_count
            }
        )
    
    def get_alerts(
        self,
        agent_id: Optional[str] = None,
        level: Optional[DriftLevel] = None,
        since: Optional[datetime] = None
    ) -> List[DriftAlert]:
        """
        Get filtered list of drift alerts
        
        Args:
            agent_id: Filter by agent ID
            level: Filter by alert level
            since: Filter alerts after this time
        
        Returns:
            List of matching alerts
        """
        alerts = self.alerts
        
        if agent_id:
            alerts = [a for a in alerts if a.agent_id == agent_id]
        
        if level:
            alerts = [a for a in alerts if a.level == level]
        
        if since:
            alerts = [
                a for a in alerts
                if datetime.fromisoformat(a.timestamp) >= since
            ]
        
        return alerts

    def export_alerts(self) -> List[Dict[str, Any]]:
        """Export recorded alerts for persistence and diagnostics."""
        return [alert.to_dict() for alert in self.alerts]

    def import_alerts(self, data: List[Dict[str, Any]]):
        """Import alerts from persisted data."""
        self.alerts = [
            self._alert_from_dict(alert_data)
            for alert_data in data
        ]
        self._rewrite_alerts()
        logger.info("Imported %d drift alerts", len(self.alerts))

    def _persist_alert(self, alert: DriftAlert):
        """Append an alert to the shared alert store."""
        if not self.alerts_path:
            return

        try:
            alert_dict = alert.to_dict()
            # Redact PII from metadata before persisting
            if "metadata" in alert_dict and isinstance(alert_dict["metadata"], dict):
                alert_dict["metadata"] = redact_for_persistence(
                    alert_dict["metadata"], context_tag=alert.context_tag or ""
                )
            with self._write_lock:
                record = get_registry().stamp(alert_dict, "drift_alert")
                append_jsonl(self.alerts_path, record)
        except Exception as e:
            logger.error("Failed to persist drift alert: %s", safe_str(e))

    def _load_alerts(self):
        """Load persisted alerts from the shared alert store."""
        if not self.alerts_path or not self.alerts_path.exists():
            return

        try:
            with open(self.alerts_path, 'r') as f:
                self.alerts = [
                    self._alert_from_dict(json.loads(line))
                    for line in f
                    if line.strip()
                ]
            logger.info("Loaded %d drift alerts", len(self.alerts))
        except Exception as e:
            logger.error("Failed to load drift alerts: %s", safe_str(e))

    def _rewrite_alerts(self):
        """Rewrite the shared alert store after explicit mutation."""
        if not self.alerts_path:
            return

        try:
            with self._write_lock:
                tmp = self.alerts_path.with_suffix(self.alerts_path.suffix + ".tmp")
                try:
                    import os
                    self.alerts_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(tmp, "w", encoding="utf-8") as f:
                        for alert in self.alerts:
                            f.write(json.dumps(alert.to_dict(), sort_keys=True) + "\n")
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp, self.alerts_path)
                except Exception:
                    tmp.unlink(missing_ok=True)
                    raise
        except Exception as e:
            logger.error("Failed to rewrite drift alerts: %s", safe_str(e))

    def _alert_from_dict(self, data: Dict[str, Any]) -> DriftAlert:
        """Restore a drift alert from persisted data."""
        return DriftAlert(
            timestamp=data['timestamp'],
            agent_id=data['agent_id'],
            metric_name=data['metric_name'],
            level=DriftLevel(data['level']),
            method=DriftMethod(data['method']),
            current_value=data['current_value'],
            baseline_value=data['baseline_value'],
            deviation=data['deviation'],
            description=data['description'],
            context_tag=data.get('context_tag'),
            metadata=data.get('metadata', {})
        )
    
    def purge_old_alerts(self) -> int:
        """Drop in-memory alerts older than *retention_hours*. Returns count removed."""
        cutoff = datetime.now(timezone.utc) - timedelta(hours=self.retention_hours)
        before_count = len(self.alerts)
        self.clear_alerts(before=cutoff)
        removed = before_count - len(self.alerts)
        if removed:
            logger.info("Drift detector: purged %d alerts older than %dh", removed, self.retention_hours)
        return removed

    def clear_alerts(self, before: Optional[datetime] = None):
        """
        Clear old alerts
        
        Args:
            before: Clear alerts before this time (default: all alerts)
        """
        if before:
            self.alerts = [
                a for a in self.alerts
                if datetime.fromisoformat(a.timestamp) >= before
            ]
        else:
            self.alerts.clear()

        self._rewrite_alerts()
        
        logger.info("Cleared drift alerts (before=%s)", before)
    
    def export_baselines(self) -> Dict[str, Any]:
        """Export all baselines for persistence"""
        return {
            key: {
                'agent_id': b.agent_id,
                'metric_name': b.metric_name,
                'mean': b.mean,
                'std_dev': b.std_dev,
                'min_value': b.min_value,
                'max_value': b.max_value,
                'sample_count': b.sample_count,
                'last_updated': b.last_updated,
                'moving_average': b.moving_average,
                'moving_window': b.moving_window
            }
            for key, b in self.baselines.items()
        }
    
    def import_baselines(self, data: Dict[str, Any]):
        """Import baselines from persisted data"""
        for key, b_data in data.items():
            self.baselines[key] = BaselineMetrics(**b_data)
            self._observation_windows.pop(key, None)
        
        logger.info("Imported %d baselines", len(data))
