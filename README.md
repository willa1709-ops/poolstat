# Poolstat

Statický přehled bazénů. Zdroje, pravidelné rozvrhy a dostupné datové feedy
jsou v `config/pools.json`; publikovaný snímek je `data/pools.json`.

## Denní aktualizace a nasazení

Stávající workflow `.github/workflows/pages.yml` běží každý den v **06:00
Europe/Prague**, tedy včetně přechodu mezi letním a zimním časem. GitHub může
plánovaný běh zpozdit nebo vynechat. V historii Actions porovnávejte
plán s časem vytvoření běhu a časem poslední publikace. Stejný postup spouští push na `main`;
jednorázově jej lze spustit také přes Actions → Pool status update → Run workflow.

1. Spustí Python a browserové regresní testy.
2. Stáhne všechny aktivní bazény podle konfigurace do `.tmp/pools.candidate.json`.
3. Ověří aktuálnost, úspěšné načtení všech oficiálních zdrojů a platnost všech
   nakonfigurovaných feedů drah. Pro dnešek i zítřek v Europe/Prague vyžaduje
   neprázdný rozpis pro každý den bez potvrzené celodenní uzavírky.
   Ověří i vykreslení kandidáta.
4. Teprve po úspěšných kontrolách nahradí `data/pools.json` a při změně vytvoří
   commit účtem `github-actions[bot]` a pushne jej na `main`.
5. Ze stejného ověřeného snímku připraví a nasadí GitHub Pages. Browserový test
   nasazeného webu kontroluje i shodu času aktualizace s právě vytvořeným snímkem.

Commit vytvořený pomocí `GITHUB_TOKEN` sám nespouští další push workflow;
nasazení proto pokračuje ve stejném běhu. Pull requesty nevytvářejí datové commity
ani nenasazují web. K zápisu je potřeba `contents: write`, pro Pages také
`pages: write` a při nasazování `id-token: write`. Pokud ochrana větve zápis
botovi zakazuje, krok push selže a nasazení se neprovede.

Chybějící rozpis pro některý požadovaný den může zastavit aktualizaci i při
přechodu na nový týden. Chyba načítání nebo validace ukončí aktualizaci neúspěšně. Předchozí verzovaná
data i nasazený web zůstanou zachované. Generátor navíc zapisuje až po validaci
a soubor nahrazuje atomicky. Případné problémy sledujte v Actions.

Výšinka v Turnově poskytuje veřejný Google kalendář programu, ale ne obsazenost
jednotlivých drah. Při otevření bazénu se proto zobrazuje neznámý počet
volných drah.
Při neúspěšném opětovném načtení stránka uchová naposledy načtený snímek
a označí výpadek. Z údajů starších než 30 hodin nezobrazuje počty volných drah.

## Mimořádný provoz

Ověřené výjimky pro konkrétní datum patří do `date_hours` v konfiguraci
bazénu. Klíčem je datum v Europe/Prague ve formátu `YYYY-MM-DD`, hodnotou
seznam intervalů nebo `[]` pro zavřeno. Výjimka platí v kartách Dnes i Zítra
a při výpočtu dostupnosti drah. Jinak aktualizace zkouší rozpoznat datovaná
oznámení na oficiálních stránkách pro dnešek i zítřek. Jednoznačné hodiny
nebo celodenní uzavření mají přednost před týdenním rozvrhem. Rozpoznaná,
ale nejednoznačná změna se zobrazí jako nepotvrzená a volné dráhy se neodhadují.
Když se žádná výjimka nerozpozná, zobrazí se běžný rozvrh.

Na Štěpánce platí pro 25m bazén kvůli závodům 12. 12. 2026 zavřeno a
13. 12. 2026 otevřeno od 15:00 podle [oznámení provozovatele](https://stepanka.bazenmb.cz/zavody-12-13-12-2026/).

Vánoční výjimky vycházejí z oznámení [Výšinky](https://www.sportturnov.cz/vanocni-oteviraci-doba-v-bazenu-vysinka/)
(22. 12. až 3. 1.) a [Jablonce](https://www.sportjablonec.cz/cs/bazen/aktuality/oteviraci-doba-o-vanocnich-prazdninach-2026)
(23. 12. až 1. 1., sloupec Bazén). Pro Jičín jsou zadaná data
od 22. 12. 2026 do 1. 1. 2027 podle
[prosincového rozpisu provozovatele (str. 2)](https://www.sport-jicin.cz/uploads/dokumenty/sport-plus/sport_plus.pdf#page=2).
Kondiční plavání v Jičíně končí 18. 12. a vrací se 5. 1.

## Místní ověření

Použijte Python 3.12, Node.js 22 a Chromium pro Playwright; závislosti instalujte
z `requirements.txt` a přes `npm ci`. Pro systémový Chromium lze nastavit
`CHROMIUM_EXECUTABLE_PATH`.

```sh
python -m unittest discover -s tests -v
npm test
python scripts/update_data.py --output .tmp/pools.candidate.json
python scripts/check_links.py --require-live --data .tmp/pools.candidate.json
DATA_FILE=.tmp/pools.candidate.json npm test
```
