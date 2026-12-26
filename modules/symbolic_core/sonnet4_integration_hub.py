"""
Claude Sonnet 4 Integration Hub for Aurora CloudBank Symbolic
Manages Sonnet 4 capabilities while preserving GPT-4o compatibility
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, Optional

import aiofiles
import yaml

logger = logging.getLogger(__name__)


@dataclass
class Sonnet4Config:
    """Configuration for the Claude Sonnet integration.

    ``model`` defaulted to ``claude-3-5-sonnet-20241022``, which was **retired
    on 2025-10-28** and returns 404. #1330 replaced the retired and fabricated
    identifiers in ``AIModel`` but did not reach this hub, which carries its own
    parallel default and is reachable from the API via ``/sonnet4/enable``.

    ``api_version`` was ``2024-06-01``; the Anthropic API version is
    ``2023-06-01``. The former is not a released version string.

    .. warning::
       ``temperature`` and ``top_p`` are **rejected with a 400 by Claude Sonnet
       5** — sampling parameters were removed on that model. They are retained
       here because callers read them and removing the fields would break
       those callers, but they must **not** be forwarded to the Messages API
       alongside ``model``. Nothing in this repository does so today: this hub
       builds configuration dicts and never calls the API itself, and its only
       consumer (``tools/validators/verify_sonnet4.py``) just displays them.
       Anything wiring this to a real request must drop both fields and steer
       with the prompt, or with ``output_config.effort``, instead.
    """

    enabled: bool = True
    enable_for_all_clients: bool = True
    api_version: str = "2023-06-01"
    model: str = "claude-sonnet-5"
    max_tokens: int = 64000
    temperature: float = 0.7
    top_p: float = 0.9
    safety_level: str = "high"
    context_window: int = 1_000_000
    preserve_4o_logic: bool = True
    fallback_model: str = "gpt-6.1-sol"


class Sonnet4IntegrationHub:
    """
    Central hub for Claude Sonnet 4 integration with Aurora system
    Ensures compatibility with existing GPT-4o infrastructure
    """

    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path or "symbolic_config.yaml"
        self.config = self._load_config()
        self.sonnet4_config = self._parse_sonnet4_config()
        self.active_clients = {}
        self.fallback_handlers = {}

    def _load_config(self) -> Dict[str, Any]:
        """Load configuration from YAML file"""
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f)
        except FileNotFoundError as exc:
            raise RuntimeError(f"Config file not found: {self.config_path}") from exc
        except yaml.YAMLError as exc:
            raise RuntimeError(f"Malformed config YAML in {self.config_path}: {exc}") from exc
        except OSError as exc:
            raise RuntimeError(f"Failed to load config {self.config_path}: {exc}") from exc

        if config is None:
            raise RuntimeError(f"Config file is empty: {self.config_path}")
        if not isinstance(config, dict):
            raise RuntimeError(f"Config root must be a mapping: {self.config_path}")

        return config

    def _parse_sonnet4_config(self) -> Sonnet4Config:
        """Parse Sonnet 4 specific configuration"""
        sonnet_config = self.config.get("claude_sonnet4", {})

        # Extract only the fields that Sonnet4Config expects
        config_fields = {
            "enabled": sonnet_config.get("enabled", True),
            "enable_for_all_clients": sonnet_config.get("enable_for_all_clients", True),
            # Defaults kept in step with Sonnet4Config above — a stale duplicate
            # here would silently reintroduce the retired identifier for any
            # config file that omits the key.
            "api_version": sonnet_config.get("api_version", "2023-06-01"),
            "model": sonnet_config.get("model", "claude-sonnet-5"),
            "max_tokens": sonnet_config.get("settings", {}).get("max_tokens", 64000),
            "temperature": sonnet_config.get("settings", {}).get("temperature", 0.7),
            "top_p": sonnet_config.get("settings", {}).get("top_p", 0.9),
            "safety_level": sonnet_config.get("settings", {}).get("safety_level", "high"),
            "context_window": sonnet_config.get("settings", {}).get("context_window", 1_000_000),
            "preserve_4o_logic": sonnet_config.get("integration", {}).get("preserve_4o_logic", True),
            "fallback_model": sonnet_config.get("integration", {}).get("fallback_model", "gpt-6.1-sol"),
        }

        return Sonnet4Config(**config_fields)

    async def enable_sonnet4_for_all_clients(self) -> Dict[str, bool]:
        """Enable Claude Sonnet 4 for all active clients"""
        results = {}

        if not self.sonnet4_config.enabled:
            logger.warning("Sonnet 4 is not enabled in configuration")
            return {"error": "Sonnet 4 not enabled"}

        # Enable for existing clients
        for client_id in self.active_clients:
            try:
                results[client_id] = await self._enable_sonnet4_for_client(client_id)
            except Exception as e:
                logger.error("Failed to enable Sonnet 4 for client %s: %s", str(client_id)[:100], str(e)[:100])
                results[client_id] = False

        # Set global flag for new clients
        self.sonnet4_config.enable_for_all_clients = True
        await self._update_config()

        logger.info("Sonnet 4 enabled for %s clients", str(len(results))[:100])
        return results

    async def _enable_sonnet4_for_client(self, client_id: str) -> bool:
        """Enable Sonnet 4 for a specific client"""
        try:
            # Initialize Sonnet 4 capabilities for client
            client_config = {
                "model": self.sonnet4_config.model,
                "api_version": self.sonnet4_config.api_version,
                "max_tokens": self.sonnet4_config.max_tokens,
                "temperature": self.sonnet4_config.temperature,
                "top_p": self.sonnet4_config.top_p,
                "safety_level": self.sonnet4_config.safety_level,
                "context_window": self.sonnet4_config.context_window,
                "preserve_4o_logic": self.sonnet4_config.preserve_4o_logic,
                "fallback_model": self.sonnet4_config.fallback_model,
            }

            # Register client with Sonnet 4 capabilities
            self.active_clients[client_id] = client_config

            # Set up fallback handler if needed
            if self.sonnet4_config.preserve_4o_logic:
                self.fallback_handlers[client_id] = self._create_fallback_handler(client_id)

            return True
        except Exception as e:
            logger.error("Failed to enable Sonnet 4 for client %s: %s", str(client_id)[:100], str(e)[:100])
            return False

    def _create_fallback_handler(self, client_id: str):
        """Create fallback handler for GPT-4o compatibility"""

        async def fallback_handler(request, error):
            logger.warning(
                "Falling back to %s for client %s: %s",
                str(self.sonnet4_config.fallback_model)[:100],
                str(client_id)[:100],
                str(error)[:100]
            )
            # Implement fallback logic here
            return await self._handle_fallback_request(request, client_id)

        return fallback_handler

    async def _handle_fallback_request(self, request, client_id: str):
        """Handle fallback requests to GPT-4o"""
        # Preserve original 4o logic while using Sonnet 4 enhancements where possible
        logger.info("Processing fallback request for client %s", str(client_id)[:100])
        # Implementation would go here
        return {
            "status": "fallback_processed",
            "model": self.sonnet4_config.fallback_model,
        }

    async def _update_config(self):
        """Update configuration file with current Sonnet 4 settings"""
        if not isinstance(self.config, dict):
            raise RuntimeError("Cannot update Sonnet 4 config because loaded config is not a mapping")

        self.config["claude_sonnet4"] = {
            "enabled": self.sonnet4_config.enabled,
            "enable_for_all_clients": self.sonnet4_config.enable_for_all_clients,
            "api_version": self.sonnet4_config.api_version,
            "model": self.sonnet4_config.model,
            "features": {
                "quantum_bridge": True,
                "symbolic_validation": True,
                "ethics_security": True,
                "reflective_autonomy": True,
                "enhanced_reasoning": True,
            },
            "settings": {
                "max_tokens": self.sonnet4_config.max_tokens,
                "temperature": self.sonnet4_config.temperature,
                "top_p": self.sonnet4_config.top_p,
                "safety_level": self.sonnet4_config.safety_level,
                "context_window": self.sonnet4_config.context_window,
            },
            "integration": {
                "aurora_compatibility": True,
                "preserve_4o_logic": self.sonnet4_config.preserve_4o_logic,
                "conflict_resolution": "merge_enhanced",
                "fallback_model": self.sonnet4_config.fallback_model,
            },
            "security": {
                "ethics_validation": True,
                "output_filtering": True,
                "content_safety": True,
                "data_privacy": True,
            },
        }

        # Use async file I/O to avoid blocking event loop
        try:
            async with aiofiles.open(self.config_path, "w", encoding="utf-8") as f:
                await f.write(yaml.safe_dump(self.config, default_flow_style=False))
        except OSError as exc:
            raise RuntimeError(f"Failed to update config {self.config_path}: {exc}") from exc

    def get_client_status(self, client_id: str) -> Dict[str, Any]:
        """Get Sonnet 4 status for a specific client"""
        if client_id in self.active_clients:
            return {
                "sonnet4_enabled": True,
                "config": self.active_clients[client_id],
                "fallback_available": client_id in self.fallback_handlers,
            }
        return {"sonnet4_enabled": False}

    def get_global_status(self) -> Dict[str, Any]:
        """Get global Sonnet 4 status"""
        return {
            "sonnet4_globally_enabled": self.sonnet4_config.enabled,
            "enable_for_all_clients": self.sonnet4_config.enable_for_all_clients,
            "active_clients": len(self.active_clients),
            "model": self.sonnet4_config.model,
            "api_version": self.sonnet4_config.api_version,
            "preserve_4o_logic": self.sonnet4_config.preserve_4o_logic,
            "fallback_model": self.sonnet4_config.fallback_model,
        }


# Global instance
sonnet4_hub = Sonnet4IntegrationHub()


async def enable_sonnet4_globally():
    """Convenience function to enable Sonnet 4 for all clients"""
    return await sonnet4_hub.enable_sonnet4_for_all_clients()
