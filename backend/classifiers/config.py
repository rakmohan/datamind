"""
ConfigClassifier — highest-priority classifier.

Reads field_mappings.yaml. If the column name has a mapping entry,
derives semantic type from the NL name using PatternClassifier-style
regex. Returns confidence=1.0 on a match (user-declared override).

This classifier exists because data warehouses often use obfuscated
column names (cst_em_ad, ord_crd_no) that no regex or LLM can infer
from the name alone.
"""

from __future__ import annotations

from typing import Any

from classifiers.base import FieldClassifier
from classifiers.types import Classification, SemanticType
from connectors.field_mappings import FieldMappingResolver, get_field_mapping_resolver
from connectors.types import FieldMeta
from logger import get_logger

logger = get_logger(__name__)

# Maps keywords in NL names → SemanticType (longest match wins)
_NL_KEYWORD_MAP: list[tuple[list[str], SemanticType]] = [
    (["social security", "ssn", "sin"],              SemanticType.SSN),
    (["credit card", "card number", "pan"],           SemanticType.CREDIT_CARD_NUMBER),
    (["cvv", "cvc", "card verification"],             SemanticType.CVV),
    (["card expir", "expiry date", "exp date"],       SemanticType.CARD_EXPIRY),
    (["bank account", "account number"],              SemanticType.BANK_ACCOUNT),
    (["routing number", "aba"],                       SemanticType.ROUTING_NUMBER),
    (["tax id", "tin", "ein"],                        SemanticType.TAX_ID),
    (["passport"],                                    SemanticType.PASSPORT_NUMBER),
    (["driver", "licence", "license"],                SemanticType.DRIVERS_LICENSE),
    (["national id", "national identification"],      SemanticType.NATIONAL_ID),
    (["email", "e-mail", "e_mail"],                   SemanticType.EMAIL),
    (["phone", "mobile", "cell", "telephone"],        SemanticType.PHONE),
    (["date of birth", "dob", "birth date", "birthdate"], SemanticType.DATE_OF_BIRTH),
    (["diagnosis", "icd", "icd10", "icd-10"],         SemanticType.DIAGNOSIS_CODE),
    (["medical record", "mrn"],                       SemanticType.MEDICAL_RECORD_NUMBER),
    (["insurance", "ins id", "insurance id"],         SemanticType.INSURANCE_ID),
    (["prescription"],                                SemanticType.PRESCRIPTION_ID),
    (["first name", "last name", "full name", "person name", "patient name"], SemanticType.PERSON_NAME),
    (["address", "street", "addr"],                   SemanticType.ADDRESS),
    (["postal code", "zip code", "postcode"],         SemanticType.POSTAL_CODE),
    (["country code", "country"],                     SemanticType.COUNTRY_CODE),
    (["ip address", "ip addr"],                       SemanticType.IP_ADDRESS),
    (["salary", "wage", "compensation"],              SemanticType.SALARY),
    (["latitude", " lat "],                           SemanticType.LATITUDE),
    (["longitude", " lon ", " lng "],                 SemanticType.LONGITUDE),
    (["currency", "amount", "price", "cost", "revenue"], SemanticType.CURRENCY_AMOUNT),
    (["url", "website", "web address"],               SemanticType.URL),
]


def _nl_to_semantic_type(nl_name: str) -> SemanticType | None:
    """Map a natural language field name to a SemanticType, or None."""
    lower = nl_name.lower()
    for keywords, semantic_type in _NL_KEYWORD_MAP:
        if any(kw in lower for kw in keywords):
            return semantic_type
    return None


class ConfigClassifier(FieldClassifier):
    """
    Classifies fields using field_mappings.yaml overrides.

    Args:
        resolver: Optional custom FieldMappingResolver. Defaults to the
                  module-level cached instance loaded from config.
    """

    def __init__(self, resolver: FieldMappingResolver | None = None) -> None:
        self._resolver = resolver or get_field_mapping_resolver()

    async def classify(
        self,
        field: FieldMeta,
        table_name: str,
        schema_name: str,
        samples: list[Any] | None = None,
    ) -> Classification:
        nl_name = self._resolver.resolve(field.name)
        if nl_name is None:
            return Classification(confidence=0.0)

        semantic_type = _nl_to_semantic_type(nl_name)
        if semantic_type is None:
            logger.debug(
                "config_classifier: mapping found but no semantic type inferred",
                field=field.name,
                nl_name=nl_name,
            )
            return Classification(confidence=0.0)

        logger.debug(
            "config_classifier: match",
            field=field.name,
            nl_name=nl_name,
            semantic_type=semantic_type.value,
        )
        return Classification.from_semantic_type(semantic_type, confidence=1.0)
