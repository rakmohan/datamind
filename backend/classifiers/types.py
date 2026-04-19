"""
Shared types for the classifier layer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SemanticType(str, Enum):
    """
    Secondary data type inferred from field name, storage type, or sampled values.
    Drives automatic PII/PCI/PHI tagging and privacy classification.
    """
    # ── String / personal identity ────────────────────────────────────────────
    EMAIL          = "EMAIL"
    PHONE          = "PHONE"
    PERSON_NAME    = "PERSON_NAME"
    ADDRESS        = "ADDRESS"
    POSTAL_CODE    = "POSTAL_CODE"
    COUNTRY_CODE   = "COUNTRY_CODE"
    URL            = "URL"
    IP_ADDRESS     = "IP_ADDRESS"
    USERNAME       = "USERNAME"

    # ── Government / financial IDs ────────────────────────────────────────────
    SSN                = "SSN"
    NATIONAL_ID        = "NATIONAL_ID"
    PASSPORT_NUMBER    = "PASSPORT_NUMBER"
    DRIVERS_LICENSE    = "DRIVERS_LICENSE"
    CREDIT_CARD_NUMBER = "CREDIT_CARD_NUMBER"
    CVV                = "CVV"
    CARD_EXPIRY        = "CARD_EXPIRY"
    BANK_ACCOUNT       = "BANK_ACCOUNT"
    ROUTING_NUMBER     = "ROUTING_NUMBER"
    TAX_ID             = "TAX_ID"

    # ── Numeric / financial ───────────────────────────────────────────────────
    CURRENCY_AMOUNT = "CURRENCY_AMOUNT"
    PERCENTAGE      = "PERCENTAGE"
    LATITUDE        = "LATITUDE"
    LONGITUDE       = "LONGITUDE"
    SALARY          = "SALARY"

    # ── Temporal ──────────────────────────────────────────────────────────────
    DATE_OF_BIRTH    = "DATE_OF_BIRTH"
    TRANSACTION_DATE = "TRANSACTION_DATE"
    EXPIRY_DATE      = "EXPIRY_DATE"
    TIMESTAMP_GENERIC = "TIMESTAMP_GENERIC"

    # ── Health / PHI ──────────────────────────────────────────────────────────
    DIAGNOSIS_CODE        = "DIAGNOSIS_CODE"
    MEDICAL_RECORD_NUMBER = "MEDICAL_RECORD_NUMBER"
    INSURANCE_ID          = "INSURANCE_ID"
    PRESCRIPTION_ID       = "PRESCRIPTION_ID"

    # ── System / generic ──────────────────────────────────────────────────────
    IDENTIFIER     = "IDENTIFIER"      # generic surrogate key / foreign key
    STATUS_CODE    = "STATUS_CODE"
    CATEGORY_CODE  = "CATEGORY_CODE"
    DESCRIPTION    = "DESCRIPTION"
    BOOLEAN_FLAG   = "BOOLEAN_FLAG"
    COUNTER        = "COUNTER"
    GENERIC        = "GENERIC"         # no semantic type inferred


# ── PII/PCI/PHI derivation ─────────────────────────────────────────────────────

_PII_TYPES: frozenset[SemanticType] = frozenset({
    SemanticType.EMAIL,
    SemanticType.PHONE,
    SemanticType.PERSON_NAME,
    SemanticType.ADDRESS,
    SemanticType.POSTAL_CODE,
    SemanticType.DATE_OF_BIRTH,
    SemanticType.SSN,
    SemanticType.NATIONAL_ID,
    SemanticType.PASSPORT_NUMBER,
    SemanticType.DRIVERS_LICENSE,
    SemanticType.IP_ADDRESS,
    SemanticType.TAX_ID,
})

_PCI_TYPES: frozenset[SemanticType] = frozenset({
    SemanticType.CREDIT_CARD_NUMBER,
    SemanticType.CVV,
    SemanticType.CARD_EXPIRY,
    SemanticType.BANK_ACCOUNT,
    SemanticType.ROUTING_NUMBER,
})

_PHI_TYPES: frozenset[SemanticType] = frozenset({
    SemanticType.DATE_OF_BIRTH,
    SemanticType.DIAGNOSIS_CODE,
    SemanticType.MEDICAL_RECORD_NUMBER,
    SemanticType.INSURANCE_ID,
    SemanticType.PRESCRIPTION_ID,
})

_HIGHLY_SENSITIVE_TYPES: frozenset[SemanticType] = frozenset({
    SemanticType.SSN,
    SemanticType.CREDIT_CARD_NUMBER,
    SemanticType.CVV,
    SemanticType.BANK_ACCOUNT,
    SemanticType.DIAGNOSIS_CODE,
    SemanticType.MEDICAL_RECORD_NUMBER,
    SemanticType.PASSPORT_NUMBER,
    SemanticType.DRIVERS_LICENSE,
    SemanticType.NATIONAL_ID,
    SemanticType.TAX_ID,
})

_SENSITIVE_TYPES: frozenset[SemanticType] = frozenset({
    SemanticType.EMAIL,
    SemanticType.PHONE,
    SemanticType.PERSON_NAME,
    SemanticType.ADDRESS,
    SemanticType.DATE_OF_BIRTH,
    SemanticType.IP_ADDRESS,
    SemanticType.SALARY,
    SemanticType.INSURANCE_ID,
    SemanticType.CARD_EXPIRY,
})

_RESTRICTED_IP_TYPES: frozenset[SemanticType] = frozenset({
    SemanticType.SSN,
    SemanticType.CREDIT_CARD_NUMBER,
    SemanticType.CVV,
    SemanticType.BANK_ACCOUNT,
    SemanticType.DIAGNOSIS_CODE,
    SemanticType.MEDICAL_RECORD_NUMBER,
    SemanticType.PASSPORT_NUMBER,
})

_CONFIDENTIAL_IP_TYPES: frozenset[SemanticType] = frozenset({
    SemanticType.SALARY,
    SemanticType.TAX_ID,
    SemanticType.ROUTING_NUMBER,
    SemanticType.INSURANCE_ID,
})


def derive_tags(semantic_type: SemanticType) -> tuple[bool, bool, bool]:
    """Return (pii, pci, phi) boolean flags for a semantic type."""
    return (
        semantic_type in _PII_TYPES,
        semantic_type in _PCI_TYPES,
        semantic_type in _PHI_TYPES,
    )


def derive_privacy_class(semantic_type: SemanticType) -> str:
    """Return PrivacyClass string for a semantic type."""
    if semantic_type in _HIGHLY_SENSITIVE_TYPES:
        return "HIGHLY_SENSITIVE"
    if semantic_type in _SENSITIVE_TYPES:
        return "SENSITIVE"
    return "INTERNAL"


def derive_ip_class(semantic_type: SemanticType) -> str:
    """Return IPClass string for a semantic type."""
    if semantic_type in _RESTRICTED_IP_TYPES:
        return "RESTRICTED"
    if semantic_type in _CONFIDENTIAL_IP_TYPES:
        return "CONFIDENTIAL"
    return "INTERNAL"


# ── Classification result ─────────────────────────────────────────────────────

@dataclass
class Classification:
    """
    Full classification result for a single field.
    All tag and class fields are derived from semantic_type automatically
    unless overridden.
    """
    semantic_type: SemanticType = SemanticType.GENERIC
    confidence: float = 0.0
    privacy_class: str = "INTERNAL"
    ip_class: str = "INTERNAL"
    pii: bool = False
    pci: bool = False
    phi: bool = False

    @classmethod
    def from_semantic_type(
        cls, semantic_type: SemanticType, confidence: float
    ) -> Classification:
        """Build a fully-derived Classification from a semantic type + confidence."""
        pii, pci, phi = derive_tags(semantic_type)
        return cls(
            semantic_type=semantic_type,
            confidence=confidence,
            privacy_class=derive_privacy_class(semantic_type),
            ip_class=derive_ip_class(semantic_type),
            pii=pii,
            pci=pci,
            phi=phi,
        )

    def needs_review(self, threshold: float = 0.8) -> bool:
        """
        Return True if this classification should be sent for HitL review.
        Triggered when privacy_class is HIGHLY_SENSITIVE or phi is True,
        and confidence is below threshold.
        """
        is_sensitive = self.privacy_class == "HIGHLY_SENSITIVE" or self.phi
        return is_sensitive and self.confidence < threshold
