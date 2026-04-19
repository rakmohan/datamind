"""
PatternClassifier — regex-based classifier.

Applies regex patterns to:
  1. The field name (e.g. column name contains "email" → EMAIL)
  2. Sampled values (e.g. values match email format → EMAIL)

Field-name patterns have confidence=0.85.
Value patterns have confidence=0.90 (observed data is stronger than names).
"""

from __future__ import annotations

import re
from typing import Any

from classifiers.base import FieldClassifier
from classifiers.types import Classification, SemanticType
from connectors.types import FieldMeta
from logger import get_logger

logger = get_logger(__name__)


# ── Field-name patterns ───────────────────────────────────────────────────────
# Each entry: (compiled_regex, SemanticType, confidence)

# Note: field names are snake_case — we match substrings (no \b) because underscores
# are word characters and \b does not split on them.
_NAME_PATTERNS: list[tuple[re.Pattern, SemanticType, float]] = [
    (re.compile(r"email|e_mail|mail_addr",              re.I), SemanticType.EMAIL, 0.90),
    (re.compile(r"phone|mobile|cell_no|tel_no|ph_no|telephone", re.I), SemanticType.PHONE, 0.90),
    (re.compile(r"(?<![a-z])ssn(?![a-z])|social_security", re.I), SemanticType.SSN, 0.95),
    (re.compile(r"credit_card|card_number|card_no|cc_no|(?<![a-z])pan(?![a-z])", re.I), SemanticType.CREDIT_CARD_NUMBER, 0.95),
    (re.compile(r"(?<![a-z])cvv(?![a-z])|(?<![a-z])cvc(?![a-z])|card_verif", re.I), SemanticType.CVV, 0.95),
    (re.compile(r"card_exp|expiry|exp_date|expiration",  re.I), SemanticType.CARD_EXPIRY, 0.90),
    (re.compile(r"bank_acct|bank_account|acct_no|account_number", re.I), SemanticType.BANK_ACCOUNT, 0.90),
    (re.compile(r"routing_no|routing_number|aba_no",     re.I), SemanticType.ROUTING_NUMBER, 0.90),
    (re.compile(r"tax_id|tax_no|(?<![a-z])tin(?![a-z])|(?<![a-z])ein(?![a-z])|vat_id", re.I), SemanticType.TAX_ID, 0.90),
    (re.compile(r"passport",                             re.I), SemanticType.PASSPORT_NUMBER, 0.90),
    (re.compile(r"(?<![a-z])dob(?![a-z])|date_of_birth|birth_date|birthdate", re.I), SemanticType.DATE_OF_BIRTH, 0.90),
    (re.compile(r"first_name|last_name|full_name|given_name|surname|(?<![a-z])fname|(?<![a-z])lname", re.I), SemanticType.PERSON_NAME, 0.85),
    (re.compile(r"address|street_addr|(?<![a-z])addr(?![a-z])",  re.I), SemanticType.ADDRESS, 0.80),
    (re.compile(r"postal_code|zip_code|postcode|zipcode", re.I), SemanticType.POSTAL_CODE, 0.85),
    (re.compile(r"country_code|country_name",            re.I), SemanticType.COUNTRY_CODE, 0.75),
    (re.compile(r"ip_addr|ip_address|inet_addr",         re.I), SemanticType.IP_ADDRESS, 0.90),
    (re.compile(r"(?<![a-z])url(?![a-z])|website|web_url|homepage", re.I), SemanticType.URL, 0.85),
    (re.compile(r"username|user_name|login_name|handle", re.I), SemanticType.USERNAME, 0.80),
    (re.compile(r"salary|wage|compensation",             re.I), SemanticType.SALARY, 0.85),
    (re.compile(r"amount|price|cost|revenue|subtotal|balance", re.I), SemanticType.CURRENCY_AMOUNT, 0.75),
    (re.compile(r"latitude|(?<![a-z])lat(?![a-z])",     re.I), SemanticType.LATITUDE, 0.80),
    (re.compile(r"longitude|(?<![a-z])lng(?![a-z])|(?<![a-z])lon(?![a-z])", re.I), SemanticType.LONGITUDE, 0.80),
    (re.compile(r"diagnosis|icd10|icd_code",             re.I), SemanticType.DIAGNOSIS_CODE, 0.90),
    (re.compile(r"(?<![a-z])mrn(?![a-z])|medical_record", re.I), SemanticType.MEDICAL_RECORD_NUMBER, 0.90),
    (re.compile(r"insurance_id|ins_id|policy_no",        re.I), SemanticType.INSURANCE_ID, 0.85),
    (re.compile(r"^is_|^has_|_flag$|_enabled$|_active$|_deleted$", re.I), SemanticType.BOOLEAN_FLAG, 0.70),
    (re.compile(r"_status$|_state$|_stage$",             re.I), SemanticType.STATUS_CODE, 0.65),
    (re.compile(r"_type$|_category$|_kind$",             re.I), SemanticType.CATEGORY_CODE, 0.65),
    (re.compile(r"description|(?<![a-z])desc(?![a-z])|notes$|comments$|remarks$", re.I), SemanticType.DESCRIPTION, 0.65),
    (re.compile(r"_count$|_cnt$|_qty$|quantity",         re.I), SemanticType.COUNTER, 0.65),
    (re.compile(r"percent|(?<![a-z])pct(?![a-z])|_rate$", re.I), SemanticType.PERCENTAGE, 0.70),
    (re.compile(r"created_at|updated_at|modified_at|_timestamp$", re.I), SemanticType.TIMESTAMP_GENERIC, 0.70),
    (re.compile(r"transaction_date|txn_date|order_date|order_dt", re.I), SemanticType.TRANSACTION_DATE, 0.80),
    (re.compile(r"_id$|_key$|_uuid$|_pk$|_fk$",         re.I), SemanticType.IDENTIFIER, 0.65),
]

# ── Value patterns ────────────────────────────────────────────────────────────
# Regex applied to string representations of sampled values.

_EMAIL_RE      = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")
_PHONE_RE      = re.compile(r"^[\+\-\.\(\)\s\d]{7,20}$")
_SSN_RE        = re.compile(r"^\d{3}-\d{2}-\d{4}$|^\d{9}$")
_CC_RE         = re.compile(r"^\d{13,19}$")
_IP4_RE        = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$")
_URL_RE        = re.compile(r"^https?://", re.I)
_POSTAL_RE     = re.compile(r"^\d{5}(-\d{4})?$|^[A-Z]\d[A-Z]\s?\d[A-Z]\d$", re.I)
_CURRENCY_RE   = re.compile(r"^[\$€£¥]?\s*\d[\d,]*\.?\d{0,4}$")
_LAT_RE        = re.compile(r"^-?([0-8]?\d|90)(\.\d+)?$")
_LON_RE        = re.compile(r"^-?(1[0-7]\d|\d{1,2})(\.\d+)?$")

_VALUE_PATTERNS: list[tuple[re.Pattern, SemanticType, float]] = [
    (_EMAIL_RE,    SemanticType.EMAIL,             0.95),
    (_SSN_RE,      SemanticType.SSN,               0.90),
    (_CC_RE,       SemanticType.CREDIT_CARD_NUMBER, 0.75),  # lower: many integers are 16 digits
    (_IP4_RE,      SemanticType.IP_ADDRESS,        0.90),
    (_URL_RE,      SemanticType.URL,               0.95),
    (_POSTAL_RE,   SemanticType.POSTAL_CODE,       0.85),
    (_CURRENCY_RE, SemanticType.CURRENCY_AMOUNT,   0.75),
    (_PHONE_RE,    SemanticType.PHONE,             0.70),
]


class PatternClassifier(FieldClassifier):
    """
    Classifies fields using regex patterns on field names and sampled values.
    """

    async def classify(
        self,
        field: FieldMeta,
        table_name: str,
        schema_name: str,
        samples: list[Any] | None = None,
    ) -> Classification:
        # 1. Field name patterns
        name_result = _classify_by_name(field.name)

        # 2. Value patterns (if samples available)
        value_result = _classify_by_values(samples) if samples else None

        # Pick the higher-confidence result
        candidates = [r for r in [name_result, value_result] if r is not None and r.confidence > 0]
        if not candidates:
            return Classification(confidence=0.0)

        best = max(candidates, key=lambda c: c.confidence)
        logger.debug(
            "pattern_classifier",
            field=field.name,
            semantic_type=best.semantic_type.value,
            confidence=best.confidence,
        )
        return best


def _classify_by_name(field_name: str) -> Classification | None:
    best_conf = 0.0
    best_type: SemanticType | None = None
    for pattern, semantic_type, confidence in _NAME_PATTERNS:
        if pattern.search(field_name):
            if confidence > best_conf:
                best_conf = confidence
                best_type = semantic_type
    if best_type and best_conf > 0:
        return Classification.from_semantic_type(best_type, best_conf)
    return None


def _classify_by_values(samples: list[Any]) -> Classification | None:
    """
    Test a random subset of non-null string samples against value patterns.
    Returns a match if ≥60% of tested samples match the same pattern.
    """
    str_samples = [str(s) for s in samples if s is not None][:50]
    if not str_samples:
        return None

    for pattern, semantic_type, confidence in _VALUE_PATTERNS:
        match_count = sum(1 for s in str_samples if pattern.match(s))
        match_ratio = match_count / len(str_samples)
        if match_ratio >= 0.6:
            return Classification.from_semantic_type(semantic_type, confidence * match_ratio)

    return None
