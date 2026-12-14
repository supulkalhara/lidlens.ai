"""
PII Guard — wraps LLM prompts/responses using LLM Guard sanitization.

Corrected imports for llm-guard v0.3.x.
Fails closed: if the guard is enabled (the default) but llm-guard cannot load,
or a scan errors, it raises instead of letting unmasked text reach a cloud model.
Set pii_guard.enabled: false in config.yaml to opt out explicitly.
"""

import logging
from config_loader import get_config

log = logging.getLogger(__name__)

_guard_available = False
Anonymize = None
Deanonymize = None
Vault = None

try:
    # llm-guard >= 0.3.x import paths
    from llm_guard.input_scanners import Anonymize
    from llm_guard.output_scanners import Deanonymize
    from llm_guard.vault import Vault
    _guard_available = True
    log.info("LLM Guard loaded successfully")
except Exception as e:  # ImportError, or a dependency that fails to load (e.g. spaCy on Python 3.14)
    log.warning(f"LLM Guard could not load ({e}); PIIGuard will refuse to run while enabled.")


class PIIGuard:
    """
    Wraps LLM Guard's Anonymize/Deanonymize scanners.

    If pii_guard.enabled is False in config.yaml, all methods are no-ops.
    If it is True and llm-guard is missing, construction raises.

    Usage:
        guard = PIIGuard()
        clean_prompt = guard.sanitize_input(raw_prompt)
        # ... send clean_prompt to LLM ...
        original_response = guard.sanitize_output(llm_response)
    """

    def __init__(self):
        config = get_config()
        pii_config = config.get("pii_guard", {})
        self.enabled = pii_config.get("enabled", True)

        if not self.enabled:
            log.warning("pii_guard.enabled=false: text is sent to the cloud model without anonymisation.")
            return
        if not _guard_available:
            raise RuntimeError(
                "pii_guard.enabled=true but llm-guard is not installed. Refusing to send text to a "
                "cloud model. Install llm-guard, or set pii_guard.enabled: false to opt out."
            )

        self.entities = pii_config.get("entities", [
            "CREDIT_CARD", "PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE"
        ])

        # Fresh Vault per instance (maps anonymized tokens ↔ original values)
        self._vault = Vault()
        self._init_scanners()

    def _init_scanners(self):
        """Initialize Anonymize/Deanonymize with current vault."""
        # llm-guard v0.3.x: Anonymize accepts 'preamble' and 'allowed_names' but
        # the recognizer_conf kwarg was removed. Use entity_types directly.
        self._input_scanner = Anonymize(
            vault=self._vault,
            entity_types=self.entities,
            language="en",
        )
        self._output_scanner = Deanonymize(vault=self._vault)

    def sanitize_input(self, text: str) -> str:
        """Anonymize PII in prompt text before sending to LLM."""
        if not self.enabled or not text:
            return text
        try:
            sanitized, is_valid, risk_score = self._input_scanner.scan("", text)
            if not is_valid:
                log.info(f"    🛡️  PII anonymized (risk: {risk_score:.2f})")
            return sanitized
        except Exception as e:
            raise RuntimeError(f"PII input scan failed; refusing to send unmasked text: {e}") from e

    def sanitize_output(self, text: str) -> str:
        """Deanonymize tokens in LLM output (restores originals in memory only)."""
        if not self.enabled or not text:
            return text
        try:
            sanitized, is_valid, risk_score = self._output_scanner.scan("", text)
            return sanitized
        except Exception as e:
            log.warning(f"    ⚠️  PII output scan error: {e} — returning original")
            return text

    def clear_vault(self):
        """Reset the vault between documents to avoid token collisions."""
        if not self.enabled:
            return
        self._vault = Vault()
        self._init_scanners()
        log.debug("PII vault cleared")
