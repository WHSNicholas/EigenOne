# -------------------------------------------------------------------------------------------------------------------- #
#                                                   Personal Finance                                                   #
#                                                 Utilities - Aliases                                                  #
# -------------------------------------------------------------------------------------------------------------------- #
"""
Name alias generation utilities for entity matching.

This module provides functions to generate common name variants and aliases
used for matching transaction descriptions to known entities.
"""

import re
from typing import Iterable


def normalise_name(name: str) -> str:
    """
    Normalise a name string for matching.

    Applies transformations to standardise names for comparison:
    - Convert to lowercase
    - Remove punctuation (replace with spaces)
    - Collapse multiple spaces to single space
    - Strip leading/trailing whitespace

    Parameters
    ----------
    name
        The name string to normalise.

    Returns
    -------
    str
        Normalised name suitable for matching.

    Examples
    --------
    >>> normalise_name("McDonald's Sydney")
    'mcdonalds sydney'
    >>> normalise_name("WOOLWORTHS (Metro)")
    'woolworths metro'
    """
    s = name.lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def generate_person_aliases(full_name: str, nicknames: Iterable[str] = ()) -> list[str]:
    """
    Generate common person-name aliases for matching transaction descriptions.

    Builds a compact set of name variants that commonly appear in bank statements
    and payment descriptors. Designed for entity matching without creating an
    unbounded number of permutations.

    The output may include:
    - First Last
    - First Middle(s) Last (when middle names are present)
    - Initial Last (using the first-name initial)
    - Uppercase versions of the above
    - Uppercase title prefixes (MR, MS, MRS, DR)
    - Full name (original casing) and full name in uppercase

    Parameters
    ----------
    full_name
        The person's full name, typically in "First Middle(s) Last" format.
        If fewer than two name parts are provided, returns the name and its
        uppercase form only.
    nicknames
        Optional nicknames to treat as alternative first names.
        For example: ["Nic", "Nick"].

    Returns
    -------
    list[str]
        A sorted list of unique alias strings.

    Notes
    -----
    - Output is deduplicated using exact string matching and then sorted.
    - Titles are emitted in uppercase only to mirror common statement formatting.
    - This function does not handle cultural naming conventions, surname particles,
      or last-name-first ordering. Extend if needed for specific locales.
    - For matching, consider normalising both sides first with `normalise_name`.

    Examples
    --------
    >>> generate_person_aliases("James Alexander Smith", nicknames=["Jim"])
    ['MR J ALEXANDER SMITH', 'MR J SMITH', 'MR JIM ALEXANDER SMITH', ...]
    """
    nicknames = list(nicknames) if nicknames else []
    aliases: set[str] = set()

    parts = full_name.split()
    if len(parts) < 2:
        aliases.add(full_name)
        aliases.add(full_name.upper())
        return sorted(aliases)

    first_name = parts[0]
    last_name = parts[-1]
    middle_names = parts[1:-1]

    # Base names to use: full first name, nicknames, and initial
    first_names = [first_name] + nicknames + [first_name[0]]

    for fn in first_names:
        # Simple: First Last
        aliases.add(f"{fn} {last_name}")

        # With middle names
        if middle_names:
            aliases.add(f"{fn} {' '.join(middle_names)} {last_name}")

        # Uppercase versions
        aliases.add(f"{fn} {last_name}".upper())

        # With titles (uppercase only, as they appear on statements)
        for title in ["MR", "MS", "MRS", "DR"]:
            aliases.add(f"{title} {fn} {last_name}".upper())
            if middle_names:
                aliases.add(f"{title} {fn} {' '.join(middle_names)} {last_name}".upper())

    # Full name variations
    aliases.add(full_name)
    aliases.add(full_name.upper())

    return sorted(aliases)