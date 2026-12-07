"""Literal term comparison; not an assessment of a person's competence."""

from dataclasses import dataclass, field
from typing import Literal

from pydantic import ValidationError

from app.ai.job_intelligence import JobRequirement, JobRequirements
from app.ai.profile_intelligence import InvalidProfileInputError, ProfileInput

MatchStatus = Literal["literal_match", "not_found_in_supplied_profile"]


def normalize_term(value: str) -> str:
    return " ".join(value.split()).casefold()


@dataclass(frozen=True, slots=True)
class RequirementMatch:
    requirement: JobRequirement = field(repr=False)
    status: MatchStatus
    classification_conflict: bool


@dataclass(frozen=True, slots=True)
class MatchingResult:
    required: tuple[RequirementMatch, ...]
    preferred: tuple[RequirementMatch, ...]
    unspecified: tuple[RequirementMatch, ...]
    profile_skills_supplied: bool


def match_profile_to_job(profile: object, job: JobRequirements) -> MatchingResult:
    try:
        source = ProfileInput.model_validate(profile)
    except ValidationError:
        raise InvalidProfileInputError("Profile input is invalid") from None
    profile_terms = {normalize_term(skill) for skill in source.skills}
    classifications: dict[str, set[str]] = {}
    for requirement in job.requirements:
        classifications.setdefault(normalize_term(requirement.skill), set()).add(
            requirement.classification
        )
    groups: dict[str, list[RequirementMatch]] = {
        "required": [],
        "preferred": [],
        "unspecified": [],
    }
    for requirement in job.requirements:
        term = normalize_term(requirement.skill)
        status: MatchStatus = (
            "literal_match" if term in profile_terms else "not_found_in_supplied_profile"
        )
        groups[requirement.classification].append(
            RequirementMatch(requirement, status, len(classifications[term]) > 1)
        )
    return MatchingResult(
        required=tuple(groups["required"]),
        preferred=tuple(groups["preferred"]),
        unspecified=tuple(groups["unspecified"]),
        profile_skills_supplied=bool(source.skills),
    )
