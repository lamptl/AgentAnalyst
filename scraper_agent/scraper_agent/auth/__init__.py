"""Authentication, session vault, secret redaction, and HITL handling."""

from scraper_agent.auth.detector import AuthDetectionResult, AuthDetector
from scraper_agent.auth.hitl import AuthHandler
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault

__all__ = [
    "AuthDetectionResult",
    "AuthDetector",
    "AuthHandler",
    "SecretRedactor",
    "SessionVault",
]
