from __future__ import annotations

from typing import Any

from .knowledge_base_service import KnowledgeBaseService


class MedicationInteractionService:
    def __init__(self, knowledge_base_service: KnowledgeBaseService | None = None) -> None:
        self.kb = knowledge_base_service or KnowledgeBaseService()

    async def review_candidate(
        self,
        candidate: dict[str, Any],
        current_medications: list[dict[str, Any]],
    ) -> dict[str, Any]:
        candidate_name = (
            candidate.get("drug_name_normalized")
            or candidate.get("generic_name")
            or candidate.get("drug_name_raw")
        )
        current_names = [med.get("name") or med.get("generic_name") for med in current_medications if med.get("is_active", True)]
        names_for_check = [candidate_name] + [name for name in current_names if name]
        interactions = await self.kb.check_interactions(names_for_check, include_external=True)

        concerns: list[dict[str, Any]] = []

        for medication in current_medications:
            same_generic = self._normalized(candidate_name) == self._normalized(medication.get("generic_name") or medication.get("name"))
            same_class = bool(candidate.get("medication_class")) and self._normalized(candidate.get("medication_class")) == self._normalized(medication.get("drug_class"))
            route_mismatch = bool(candidate.get("route_of_administration")) and bool(medication.get("route")) and self._normalized(candidate.get("route_of_administration")) != self._normalized(medication.get("route"))

            if same_generic:
                concerns.append(
                    {
                        "kind": "duplicate_therapy",
                        "severity": "moderate",
                        "summary": "I found a possible duplicate medication worth reviewing.",
                        "details": f"{candidate_name} may already be active in the chart.",
                        "related_medication": medication.get("name"),
                    }
                )
            elif same_class:
                concerns.append(
                    {
                        "kind": "class_overlap",
                        "severity": "moderate",
                        "summary": "I found a possible duplicate therapy signal worth reviewing.",
                        "details": f"Both medications appear to be in the {candidate.get('medication_class')} class.",
                        "related_medication": medication.get("name"),
                    }
                )

            if same_generic and route_mismatch:
                concerns.append(
                    {
                        "kind": "route_mismatch",
                        "severity": "caution",
                        "summary": "I found a possible route mismatch worth reviewing.",
                        "details": f"Same medication appears with a different route: {candidate.get('route_of_administration')} vs {medication.get('route')}.",
                        "related_medication": medication.get("name"),
                    }
                )

        if not candidate.get("strength_value"):
            concerns.append(
                {
                    "kind": "dose_ambiguity",
                    "severity": "caution",
                    "summary": "Dose details were incomplete, so this import should be reviewed before relying on it.",
                    "details": "The printed document did not yield a clearly structured strength value.",
                    "related_medication": None,
                }
            )

        if candidate.get("taper_schedule"):
            concerns.append(
                {
                    "kind": "taper_schedule",
                    "severity": "caution",
                    "summary": "A taper schedule was detected and should be reviewed carefully.",
                    "details": candidate.get("taper_schedule"),
                    "related_medication": None,
                }
            )

        summary = "No new concerns were detected from the current medication list."
        if interactions:
            summary = "I found a possible interaction worth reviewing."
        elif concerns:
            summary = "I found a possible medication concern worth reviewing."

        return {
            "candidate_id": candidate.get("candidate_id"),
            "interactions": interactions,
            "concerns": concerns,
            "summary": summary,
        }

    def _normalized(self, value: Any) -> str:
        return str(value or "").strip().lower()
