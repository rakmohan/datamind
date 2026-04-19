"""
SampleClassifier — infers semantic type from sampled field values via LLM.

Sends up to 20 sample values to the LLM and asks it to identify the semantic type.
More reliable than name-based classification when field names are obfuscated or
non-descriptive, because the actual data content is unambiguous.

Returns confidence=0.0 if no samples are available.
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
You are a data classification expert. Analyse sample values from a database field
and identify the semantic type of the data.

Respond with a JSON object:
{
  "semantic_type": "<SEMANTIC_TYPE>",
  "confidence": <float between 0.0 and 1.0>,
  "reasoning": "<one sentence>"
}

Valid semantic types:
EMAIL, PHONE, PERSON_NAME, ADDRESS, POSTAL_CODE, COUNTRY_CODE, URL, IP_ADDRESS,
USERNAME, SSN, NATIONAL_ID, PASSPORT_NUMBER, DRIVERS_LICENSE, CREDIT_CARD_NUMBER,
CVV, CARD_EXPIRY, BANK_ACCOUNT, ROUTING_NUMBER, TAX_ID, CURRENCY_AMOUNT,
PERCENTAGE, LATITUDE, LONGITUDE, SALARY, DATE_OF_BIRTH, TRANSACTION_DATE,
EXPIRY_DATE, TIMESTAMP_GENERIC, DIAGNOSIS_CODE, MEDICAL_RECORD_NUMBER,
INSURANCE_ID, PRESCRIPTION_ID, IDENTIFIER, STATUS_CODE, CATEGORY_CODE,
DESCRIPTION, BOOLEAN_FLAG, COUNTER, GENERIC

Use GENERIC if none of the above apply.
"""


class SampleClassifier(FieldClassifier):
    """
    Classifies fields by asking the LLM to analyse sample values.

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
        if not samples:
            return Classification(confidence=0.0)

        # Deduplicate, limit, stringify
        seen: set[str] = set()
        unique_samples: list[str] = []
        for s in samples:
            sv = str(s)
            if sv not in seen:
                seen.add(sv)
                unique_samples.append(sv)
            if len(unique_samples) >= 20:
                break

        prompt = (
            f"Field name: {field.name}\n"
            f"Storage type: {field.storage_type}\n"
            f"Table: {table_name} (schema: {schema_name})\n"
            f"Sample values ({len(unique_samples)}):\n"
            + "\n".join(f"  - {v}" for v in unique_samples)
        )

        try:
            result = await self._llm.complete_json(prompt, system=_SYSTEM)
        except Exception as exc:
            logger.warning(
                "sample_classifier llm error",
                field=field.name,
                error=str(exc),
            )
            return Classification(confidence=0.0)

        raw_type = str(result.get("semantic_type", "GENERIC")).upper()
        confidence = float(result.get("confidence", 0.0))

        if raw_type not in _VALID_TYPES:
            logger.warning(
                "sample_classifier unknown semantic_type", raw=raw_type
            )
            raw_type = "GENERIC"

        semantic_type = SemanticType(raw_type)
        logger.debug(
            "sample_classifier",
            field=field.name,
            semantic_type=semantic_type.value,
            confidence=confidence,
            reasoning=result.get("reasoning", ""),
        )
        return Classification.from_semantic_type(semantic_type, confidence)
