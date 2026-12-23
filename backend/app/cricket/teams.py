"""Made-up teams and players. The match is simulated, so no real names."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Team:
    name: str
    short: str
    players: tuple[str, ...]  # batting order, 11 players
    bowlers: tuple[str, ...]  # who bowls, at least 5
    keeper: str
    captain: str


TEAMS: tuple[Team, ...] = (
    Team(
        "Tigers", "TIG",
        ("A. Menon", "K. Iyer", "D. Kulkarni", "S. Rao", "R. Bhat", "V. Nair",
         "P. Hegde", "M. Shetty", "J. Pai", "N. Gowda", "T. Kamath"),
        ("P. Hegde", "M. Shetty", "J. Pai", "N. Gowda", "T. Kamath", "V. Nair"),
        "R. Bhat", "K. Iyer",
    ),
    Team(
        "Kites", "KIT",
        ("L. Fernandes", "H. Desai", "Y. Joshi", "C. Pinto", "Z. Khan", "I. Das",
         "U. Mehta", "O. Shah", "E. Kapoor", "B. Sethi", "G. Reddy"),
        ("U. Mehta", "O. Shah", "E. Kapoor", "B. Sethi", "G. Reddy", "I. Das"),
        "Z. Khan", "C. Pinto",
    ),
    Team(
        "Rhinos", "RHI",
        ("F. Mathew", "Q. Siddiqui", "W. Bose", "A. Chatterjee", "S. Pillai", "D. Thomas",
         "K. Varghese", "L. Naidu", "M. Rawat", "P. Ghosh", "R. Sinha"),
        ("K. Varghese", "L. Naidu", "M. Rawat", "P. Ghosh", "R. Sinha", "D. Thomas"),
        "S. Pillai", "A. Chatterjee",
    ),
    Team(
        "Comets", "COM",
        ("N. Arora", "T. Malhotra", "V. Chopra", "H. Saxena", "J. Dutta", "Y. Mishra",
         "C. Banerjee", "E. Patil", "G. Shinde", "I. Jadhav", "B. Pawar"),
        ("C. Banerjee", "E. Patil", "G. Shinde", "I. Jadhav", "B. Pawar", "Y. Mishra"),
        "J. Dutta", "H. Saxena",
    ),
)

TEAMS_BY_NAME = {t.name: t for t in TEAMS}


def pairing_for_run(run: int) -> tuple[Team, Team]:
    """Which two teams play in loop number `run`, cycling through all pairs."""
    pairs = [(a, b) for i, a in enumerate(TEAMS) for b in TEAMS[i + 1:]]
    home, away = pairs[(run - 1) % len(pairs)]
    return (home, away) if run % 2 else (away, home)


def all_player_names() -> set[str]:
    return {p for t in TEAMS for p in t.players}
