"""Subtitrare pentru filmul de pe YouTube: No Retreat, No Surrender 2 (1987).

Film: https://www.youtube.com/watch?v=qL3KeUDW9T0
Pornire: dublu-click pe "Porneste subtitrarea YouTube.bat", apoi pui filmul pe tot ecranul.

Foloseste acelasi mecanism ca subtitrare_vimeo.py (cele doua fisiere trebuie sa
stea in acelasi folder), dar cu alt film, alta subtitrare si setari salvate separat.
"""
import subtitrare_vimeo as motor

SETARI = {
    "srt": "No Retreat, No Surrender 2 - Raging Thunder.srt",
    "film": "No Retreat No Surrender 2",  # titlul filmului, asa cum apare in Chrome
    "durata": 6258.2,
    # Fara decalaj: comparat cu vocile pe tot filmul, SRT-ul se potriveste exact.
    "decalaje": {},                       # corectia ta manuala, din butoane sau taste
    "taieturi": {},
    "marime": 100,
}

if __name__ == "__main__":
    motor.main(SETARI, motor.FOLDER / "subtitrare_youtube_config.json")
