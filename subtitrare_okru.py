"""Subtitrare pentru filmul de pe ok.ru: Sleeping with the Enemy (1991).

Film: https://ok.ru/video/1078124022319
Pornire: dublu-click pe "Porneste subtitrarea ok.ru.bat", apoi pui filmul pe tot ecranul.

Foloseste acelasi mecanism ca subtitrare_vimeo.py (cele doua fisiere trebuie sa
stea in acelasi folder), dar cu alt film, alta subtitrare si setari salvate separat.
"""
import subtitrare_vimeo as motor

SRT = "Sleeping.with.the.Enemy.1991.DVDRip.XviD.AR.srt"

SETARI = {
    "srt": SRT,
    "film": "Sleeping With The Enemy",  # titlul filmului, asa cum apare in Chrome
    "durata": 5858.4,                   # ok.ru schimba uneori titlul in "Реклама"
    "decalaje": {},                     # corectia ta manuala, din butoane sau taste
    # Versiunea de pe ok.ru are alt montaj decat cea pentru care s-a facut SRT-ul,
    # deci decalajul se schimba de doua ori. Masurat dupa vocile din film:
    "taieturi": {SRT: [
        [0, 1.3],        # inceputul filmului
        [400, -59.3],    # dupa ce din film lipseste aproximativ un minut
        [4850, -57.3],   # ultima parte, de la aproximativ 1:21
    ]},
    "marime": 100,
}

if __name__ == "__main__":
    motor.main(SETARI, motor.FOLDER / "subtitrare_okru_config.json")
