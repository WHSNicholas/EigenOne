# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                               Configurations - Loader                                                #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Configuration loader for Personal Finance application.

This module handles loading and parsing of YAML configuration files for entities and accounts, providing a centralised
configuration object with efficient lookup capabilities.
"""


# %% 1. Preamble ---------------------------------------------------------------------------------------------
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5
from dataclasses import dataclass, field

import yaml

from finance.models.account import Account, BankDetails, SubAccount
from finance.models.entity import Entity, EntityType
from utils.aliases import generate_person_aliases
from utils.constants import NAMESPACE

# %% 2. UUID -------------------------------------------------------------------------------------------------
def generate_uuid(id_string: str) -> UUID:
    """
    Generate a deterministic UUID from a stable string identifier.

    Parameters
    ----------
    id_string
        A stable identifier such as "james_smith" or "anz_everyday". Use a consistent prefix to avoid
        accidental collisions across domains.

    Returns
    -------
    UUID
        A UUID derived using uuid5(namespace, id_string).

    Notes
    -----
    - uuid5 is deterministic: the same input string returns the same UUID.
    - This is different from uuid4, which is random.

    Examples
    --------
    generate_uuid("james_smith") always returns the same UUID.
    """
    return uuid5(NAMESPACE, id_string)


# %% 3. Loader -----------------------------------------------------------------------------------------------
@dataclass
class FinanceConfig:
    """
    In-memory configuration loaded from YAML.

    FinanceConfig stores the canonical entity and account objects keyed by their YAML keys, plus secondary indexes for
    fast lookups by UUID and bank account number.

    Notes
    -----
    The secondary indexes are populated in load_config(). They are kept as plain dicts because they are small and
    frequently queried during imports and reconciliation.

    Examples
    --------
    config = load_config("config")
    config.get_account("anz_everyday")
    config.get_account_by_bank_number("062000-12345678")
    """

    # Primary registries (keyed by YAML key)
    entities: dict[str, Entity] = field(default_factory=dict)
    accounts: dict[str, Account] = field(default_factory=dict)

    # Secondary indexes for lookup convenience
    entities_by_id: dict[UUID, Entity] = field(default_factory=dict)
    accounts_by_id: dict[UUID, Account] = field(default_factory=dict)

    # Map BSB-account_number -> Account for statement import matching
    accounts_by_bank_number: dict[str, Account] = field(default_factory=dict)

    def get_entity(self, key: str) -> Entity | None:
        """
        Fetch an entity by its YAML key.

        Parameters
        ----------
        key
            The entity key as defined in entities.yaml.

        Returns
        -------
        Entity | None
            The matching Entity, or None if not found.
        """
        return self.entities.get(key)

    def get_entity_by_id(self, entity_id: UUID) -> Entity | None:
        """
        Fetch an entity by UUID.

        Parameters
        ----------
        entity_id
            The entity UUID.

        Returns
        -------
        Entity | None
            The matching Entity, or None if not found.
        """
        return self.entities_by_id.get(entity_id)

    def get_account(self, key: str) -> Account | None:
        """
        Fetch an account by its YAML key.

        Parameters
        ----------
        key
            The account key as defined in accounts.yaml.

        Returns
        -------
        Account | None
            The matching Account, or None if not found.
        """
        return self.accounts.get(key)

    def get_account_by_id(self, account_id: UUID) -> Account | None:
        """
        Fetch an account by UUID.

        Parameters
        ----------
        account_id
            The account UUID.

        Returns
        -------
        Account | None
            The matching Account, or None if not found.
        """
        return self.accounts_by_id.get(account_id)

    def get_account_by_bank_number(self, full_number: str) -> Account | None:
        """
        Fetch an account by bank routing identifier.

        Parameters
        ----------
        full_number
            The BSB-account_number string in the same format as BankDetails.full_number.

        Returns
        -------
        Account | None
            The matching Account, or None if not found.
        """
        return self.accounts_by_bank_number.get(full_number)


def load_entities(yaml_path: Path | str) -> dict[str, Entity]:
    """
    Load entities from a YAML configuration file.

    Parameters
    ----------
    yaml_path
        Path to entities.yaml.

    Returns
    -------
    dict[str, Entity]
        Mapping from entity key to Entity model.

    Notes
    -----
    - Entity IDs are generated deterministically from the entity key.
    - People use generated aliases (full name variants + nicknames) to improve matching.
    - Other entity types use explicit aliases provided in YAML.

    Examples
    --------
    entities = load_entities("config/entities.yaml")
    entities["anz"].name
    """
    yaml_path = Path(yaml_path)

    with open(yaml_path) as f:
        data = yaml.safe_load(f)

    entities = {}

    # Each section maps keys to configuration objects. The section also determines EntityType.
    for section in ["people", "employers", "institutions", "merchants"]:
        section_data = data.get(section, {}) or {}

        type_map = {
            "people": EntityType.PERSON,
            "employers": EntityType.EMPLOYER,
            "institutions": EntityType.INSTITUTION,
            "merchants": EntityType.MERCHANT,
        }
        entity_type = type_map.get(section, EntityType.OTHER)

        for key, item in section_data.items():
            # Deterministic ID: stable across runs for the same YAML key.
            entity_id = generate_uuid(f"entity:{key}")

            # People: generate a compact set of realistic name variants for statement matching.
            if section == "people":
                aliases = generate_person_aliases(
                    item["name"],
                    item.get("nicknames", [])
                )
            else:
                aliases = item.get("aliases", [])

            entity = Entity(
                id=entity_id,
                key=key,
                name=item["name"],
                entity_type=entity_type,
                aliases=aliases,
            )

            entities[key] = entity

    return entities


def load_accounts(yaml_path: Path | str, entities: dict[str, Entity]) -> dict[str, Account]:
    """
    Load accounts from a YAML configuration file.

    Parameters
    ----------
    yaml_path
        Path to accounts.yaml.
    entities
        Entities loaded from entities.yaml, used to resolve owner and institution ids.

    Returns
    -------
    dict[str, Account]
        Mapping from account key to Account model.

    Notes
    -----
    - Accounts are grouped under assets, liabilities, and equity sections.
    - Account IDs are deterministic from the account key.
    - Owners may be specified as either a single owner (owner) or multiple owners (owners).
    - bank_details is optional and is used for statement import matching.

    Examples
    --------
    accounts = load_accounts("config/accounts.yaml", entities)
    accounts["anz_everyday"].owner_ids
    """
    yaml_path = Path(yaml_path)

    with open(yaml_path) as f:
        data = yaml.safe_load(f)

    accounts = {}

    # accounts.yaml is organised into accounting sections. The section provides the default AccountType.
    for section in ["assets", "liabilities", "equity"]:
        section_data = data.get(section, {}) or {}

        # Default type comes from the section name, but can be overridden per-account in YAML.
        section_to_type = {
            "assets": "asset",
            "liabilities": "liability",
            "equity": "equity",
        }
        default_account_type = section_to_type[section]

        for key, item in section_data.items():
            # Deterministic account id derived from the account key.
            account_id = generate_uuid(f"account:{key}")

            # Owners
            owners_value = item.get("owners", None)
            if owners_value is None:
                owners_value = item.get("owner", None)

            if owners_value is None:
                owner_ids: list[UUID] = []
            elif isinstance(owners_value, str):
                owner_keys = [owners_value]
                owner_ids = [
                    (entities[ok].id if ok in entities else generate_uuid(f"entity:{ok}"))
                    for ok in owner_keys
                ]
            elif isinstance(owners_value, list):
                owner_keys = [str(ok) for ok in owners_value if ok is not None and str(ok).strip()]
                owner_ids = [
                    (entities[ok].id if ok in entities else generate_uuid(f"entity:{ok}"))
                    for ok in owner_keys
                ]
            else:
                raise ValueError(
                    f"Account {key!r} has invalid owners field type: {type(owners_value).__name__}. "
                    "Use 'owner' as a string or 'owners' as a list of strings."
                )

            if len(owner_ids) == 0:
                raise ValueError(
                    f"Account {key!r} must specify at least one owner via 'owner' or 'owners' in accounts.yaml"
                )

            # Optional financial institution (e.g., ANZ). Used for reporting and import routing.
            institution_key = item.get("institution")
            institution_entity = entities.get(institution_key) if institution_key else None
            institution_id = institution_entity.id if institution_entity else None

            # Optional bank details used to match statement lines to the correct internal account.
            bank_details = None
            if "bank_details" in item:
                bd = item["bank_details"]
                bank_details = BankDetails(
                    bsb=bd["bsb"],
                    account_number=bd["account_number"],
                )

            # Optional subaccounts (buckets) within the account for internal goal tracking.
            subaccounts = []
            for sa in item.get("subaccounts", []):
                subaccounts.append(SubAccount(
                    name=sa["name"],
                    target=Decimal(str(sa["target"])) if sa.get("target") else None,
                ))

            # opening_date may be parsed by YAML as a date, or may come through as a string.
            opening_date = None
            if "opening_date" in item:
                od = item["opening_date"]
                if isinstance(od, date):
                    opening_date = od
                else:
                    opening_date = date.fromisoformat(str(od))

            account = Account(
                id=account_id,
                key=key,
                name=item["name"],
                account_type=item.get("type", default_account_type),
                sub_type=item.get("sub_type", "other_asset"),
                owner_ids=owner_ids,
                institution_id=institution_id,
                opening_date=opening_date,
                opening_balance=Decimal(str(item.get("opening_balance", 0))),
                bank_details=bank_details,
                subaccounts=subaccounts,
                notes=item.get("notes"),
            )

            accounts[key] = account

    return accounts


def load_config(config_dir: Path | str | None = None) -> FinanceConfig:
    """
    Load the full configuration (entities and accounts) and build lookup indexes.

    Parameters
    ----------
    config_dir
        Directory containing entities.yaml and accounts.yaml. If None, uses the directory containing this loader module.

    Returns
    -------
    FinanceConfig
        A populated FinanceConfig including secondary lookup indexes.

    Notes
    -----
    This is the recommended entry point for configuration loading.

    Examples
    --------
    config = load_config("config")
    config.get_account_by_id(config.accounts["anz_everyday"].id)
    """
    # Default to the config files colocated with this module, but allow an override.
    if config_dir is None:
        config_dir = Path(__file__).parent
    else:
        config_dir = Path(config_dir)

    # Expect standard filenames in the config directory.
    entities_path = config_dir / "entities.yaml"
    accounts_path = config_dir / "accounts.yaml"

    entities = load_entities(entities_path)
    accounts = load_accounts(accounts_path, entities)

    config = FinanceConfig(
        entities=entities,
        accounts=accounts,
    )

    # Build secondary indexes for fast lookups during import and reconciliation.
    for entity in entities.values():
        config.entities_by_id[entity.id] = entity

    for account in accounts.values():
        config.accounts_by_id[account.id] = account
        if account.bank_details:
            config.accounts_by_bank_number[account.bank_details.full_number] = account

    return config



# %% 4. Account Registry -------------------------------------------------------------------------------------
def build_account_registry(config: FinanceConfig):
    """
    Build an AccountRegistry for statement importers.

    Parameters
    ----------
    config
        Loaded configuration containing accounts and their optional bank_details.

    Returns
    -------
    AccountRegistry
        Registry mapping BSB/account_number identifiers to internal account UUIDs.

    Notes
    -----
    This registry is used by importers (for example, ANZ PDF parsing) to map statement account numbers to the correct
    internal Account.

    Examples
    --------
    registry = build_account_registry(load_config("config"))
    """
    # Local import to avoid hard dependency if statement importers are optional.
    from finance.importers.pdf import AccountRegistry

    registry = AccountRegistry()

    # Only accounts with bank_details can be matched from bank statements.
    for account in config.accounts.values():
        if account.bank_details:
            registry.register(
                bsb=account.bank_details.bsb,
                account_number=account.bank_details.account_number,
                account_id=account.id,
                name=account.name,
            )

    return registry