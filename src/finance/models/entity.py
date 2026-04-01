# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                              Finance - Models - Entity                                               #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Entity models for the personal finance system.

This module defines the Entity model which represents real-world counterparties and stakeholders
in the finance system. Entities are used for counterparty attribution on transactions, normalising
statement variants via aliases, and reporting (spend by merchant, income by employer).

Key Components
--------------
Entity
    A canonical party such as a person, merchant, employer, or institution.
EntityType
    Classification for the type of entity (employer, merchant, person, institution, other).

Example
-------
    from finance.models.entity import Entity, EntityType

    woolworths = Entity(
        key="merchants.woolworths",
        name="Woolworths",
        entity_type=EntityType.MERCHANT,
        aliases=["woolworths", "ww metro", "woolworths metro"],
    )

    employer = Entity(
        key="employers.acme",
        name="Acme Corporation",
        entity_type=EntityType.EMPLOYER,
        aliases=["acme corp", "acme pty ltd"],
    )
"""

# %% 1. Preamble ---------------------------------------------------------------------------------------------
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


# %% 2. Entity Type ------------------------------------------------------------------------------------------
class EntityType(str, Enum):
    """
    Classification for an Entity.

    Captures what kind of real-world party an entity represents so that downstream logic
    (matching, reporting, defaults) can treat different parties appropriately.

    Attributes:
        EMPLOYER: An employer or payroll-paying organization.
        MERCHANT: A retailer/merchant/service provider (supermarkets, subscriptions).
        PERSON: An individual person (you, partner, friends).
        INSTITUTION: A financial or government institution (banks, ATO, Centrelink).
        OTHER: Catch-all when a more specific classification is not needed.
    """

    EMPLOYER = "employer"
    MERCHANT = "merchant"
    PERSON = "person"
    INSTITUTION = "institution"
    OTHER = "other"


# %% 3. Entity -----------------------------------------------------------------------------------------------
class Entity(BaseModel):
    """
    A canonical party in the finance system.

    Represents a real-world counterparty or stakeholder such as a person, merchant, employer,
    or institution. Entities are primarily used for:
        - Counterparty attribution on transactions (e.g., salary from an employer)
        - Normalising many statement variants to one concept via aliases
        - Reporting (spend by merchant, income by employer, transfers to institutions)

    Attributes:
        id: Internal unique identifier (UUID). Generated automatically unless supplied.
        key: Stable, human-readable identifier for configuration linking (e.g., "merchants.coles").
        name: Display name for the entity (e.g., "Coles", "Meridian Financial Group").
        entity_type: High-level classification from EntityType.
        aliases: Alternate strings for matching bank statement text (case variants, abbreviations).
        notes: Optional free-text notes (matching hints, contextual information).

    Example:
        >>> coles = Entity(
        ...     key="merchants.coles",
        ...     name="Coles",
        ...     entity_type=EntityType.MERCHANT,
        ...     aliases=["coles", "coles express", "coles online"],
        ... )
    """

    # Identity
    id: UUID = Field(default_factory=uuid4)
    key: str = Field(min_length=1, max_length=100)

    # Core fields
    name: str = Field(min_length=1, max_length=200)
    entity_type: EntityType = EntityType.OTHER
    aliases: list[str] = Field(default_factory=list)
    notes: str | None = None