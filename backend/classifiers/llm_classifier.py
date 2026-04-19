"""
LLMClassifier — infers semantic type from field metadata alone (no samples).

Used as the fallback when no samples are available or when higher-priority
classifiers have low confidence. Sends field name, storage type, table context,
and tech_definition to the LLM.

Lower confidence than SampleClassifier because metadata is less definitive
than actual data content.
"""

from __future__ import annotations

from typing import Any

from classifiers.base import FieldClassifier
from classifiers.types import Classification, SemanticType
from connectors.types import FieldMeta
from llm.base import LLMProvider
from logger import get_logger

logger = get_logger(__name__)

_VALID_TYPES = {t.value for t in SemanticType}

_SYSTEM = """\
You are a data governance expert. Based on the field metadata provided,
identify the most likely semantic type of the database field.

Respond with a JSON object:
{
  "semantic_type": "<SEMANTIC_TYPE>",
  "confidence": <float between 0.0 and 1.0>,
  "reasoning": "<one sentence>"
}

Set confidence lower if the field name is ambiguous or generic.
Use GENERIC if no specific semantic type is appropriate.

Valid semantic types:
EMAIL, PHONE, PERSON_NAME, ADDRESS, POSTAL_CODE, COUNTRY_CODE, URL, IP_ADDRESS,
USERNAME, SSN, NATIONAL_ID, PASSPORT_NUMBER, DRIVERS_LICENSE, CREDIT_CARD_NUMBER,
CVV, CARD_EXPIRY, BANK_ACCOUNT, ROUTING_NUMBER, TAX_ID, CURRENCY_AMOUNT,
PERCENTAGE, LATITUDE, LONGITUDE, SALARY, DATE_OF_BIRTH, TRANSACTION_DATE,
EXPIRY_DATE, TIMESTAMP_GENERIC, DIAGNOSIS_CODE, MEDICAL_RECORD_NUMBER,
INSURANCE_ID, PRESCRIPTION_ID, IDENTIFIER, STATUS_CODE, CATEGORY_CODE,
DESCRIPTION, BOOLEAN_FLAG, COUNTER, GENERIC
"""


class LLMClassifier(FieldClassifier):
    """
    Classifies fields by asking the LLM to reason about metadata only.

    Args:
        llm: LLMProvider instance.
    """

    def __init__(self, llm: LLMProvider) -> None:
        self._llm = llm

    async def classify(
        self,
        field: FieldMeta,
        table_name: str,
        schema_name: str,
        samples: list[Any] | None = None,
    ) -> Classification:
        tech_def_line = (
            f"Technical description: {field.tech_definition}\n"
            if field.tech_definition
            else ""
        )
        prompt = (
            f"Field name: {field.name}\n"
            f"Storage type: {field.storage_type}\n"
            f"Nullable: {field.is_nullable}\n"
            f"Table: {table_name}\n"
            f"Schema: {schema_name}\n"
            + tech_def_line
        )

        try:
            result = await self._llm.complete_json(prompt, system=_SYSTEM)
        except Exception as exc:
            logger.warning(
                "llm_classifier error", field=field.name, error=str(exc)
            )
            return Classification(confidence=0.0)

        raw_type = str(result.get("semantic_type", "GENERIC")).upper()
        confidence = float(result.get("confidence", 0.0))

        if raw_type not in _VALID_TYPES:
            logger.warning("llm_classifier unknown semantic_type", raw=raw_type)
            raw_type = "GENERIC"

        # Cap LLM metadata-only confidence at 0.85 — metadata is less reliable
        # than observed sample values
        confidence = min(confidence, 0.85)

        semantic_type = SemanticType(raw_type)
        logger.debug(
            "llm_classifier",
            field=field.name,
            semantic_type=semantic_type.value,
            confidence=confidence,
        )
        return Classification.from_semantic_type(semantic_type, confidence)
