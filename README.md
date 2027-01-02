# Poolstat

Statický přehled bazénů. Zdroje, pravidelné rozvrhy a dostupné datové feedy
jsou v `config/pools.json`; publikovaný snímek je `data/pools.json`.

## Denní aktualizace a nasazení

Workflow `.github/workflows/pages.yml` má hlavní plán v **05:17** a záložní
plán v **08:17** v pásmu **Europe/Prague**. Plánované běhy, push na
`main` a ruční aktualizace na `main` sdílejí zámek od načtení po nasazení.
Záložní běh přeskočí práci, pokud je poslední commit denní datová
aktualizace a GitHub Pages už poskytují shodný úplný snímek z dnešního
pražského data. Chybějící údaje o drahách, jiný snímek na Pages nebo
nedostupnost Pages vedou k dalšímu pokusu. GitHub může zpozdit oba plány.
Ruční spuštění je dostupné v Actions → Pool status update → Run workflow
s větví `main`; kontrolu již publikovaného snímku přeskočí.

1. Spustí Python a browserové regresní testy.
2. Stáhne všechny aktivní bazény podle konfigurace do `.tmp/pools.candidate.json`.
3. Ověří aktuálnost, úspěšné načtení oficiálních zdrojů, formát a původ drah
   a vykreslení kandidáta. Chybějící dny u feedů zapíše do `lane_feed_gaps`
   a na kartě daného bazénu je označí jako nedostupné. Ostatní dostupné
   údaje se zveřejní. Potvrzená celodenní uzavírka rozpis pro svůj den
   nevyžaduje.
4. Z kandidáta připraví web a ověří jeho fungování offline.
5. Teprve po úspěšných kontrolách nahradí `data/pools.json` a při změně vytvoří
   commit účtem `github-actions[bot]` a pushne jej na `main`.
6. Ověřený web nasadí na GitHub Pages. Browserový test
   nasazeného webu kontroluje i shodu času aktualizace s právě vytvořeným snímkem.

Commit vytvořený pomocí `GITHUB_TOKEN` sám nespouští další push workflow;
nasazení proto pokračuje ve stejném běhu. Pull requesty nevytvářejí datové commity
ani nenasazují web. K zápisu je potřeba `contents: write`, pro Pages také
`pages: write` a při nasazování `id-token: write`. Pokud ochrana větve zápis
botovi zakazuje, krok push selže a nasazení se neprovede.

Chyba načítání oficiálních stránek nebo neplatný formát dat zablokuje zápis
kandidáta. Generátor zapisuje atomicky po validaci. Přísná kontrola bez
`--allow-missing-lanes` navíc vyžaduje neprázdný rozpis pro každý z obou
dnů bez potvrzené celodenní uzavírky. Výsledky provozních kontrol a report
externích odkazů jsou v Actions.

Výšinka používá tři veřejné kalendáře z [webu provozovatele](https://www.sportturnov.cz/sportoviste/bazen-vysinka/).
Zpracovávají se opakování, přesuny a výjimky v pražském čase. Započítají se
výslovné bloky pro veřejnost, v hlavním kalendáři také [ranní plavání](https://www.sportturnov.cz/bazen-vysinka-vstupuje-do-nove-sezony/)
v pondělí a ve středu 06:30–07:30. Školní a klubové lekce ani aqua aerobic se
nezapočítávají. Uzavírky a sanitace se odečtou. Samotné školní prázdniny
neznamenají uzavření bazénu. Ověřené výjimky date_hours a datovaná oznámení
na webu mají přednost. Při výpadku se běžný rozvrh označí jako nepotvrzený.
Výšinka vyhrazuje vždy celý bazén. Nastavení whole_pool_public proto při
potvrzeném veřejném plavání přiřadí všechny čtyři dráhy. Jde o vyhrazení
drah pro veřejnost, počet plavců ve vodě se nesleduje.

Při neúspěšném opětovném načtení stránka uchová naposledy načtený snímek
a označí výpadek. Z údajů starších než 30 hodin nezobrazuje počty volných drah.

## Výhled a hodinové aktualizace

V 06:37 až 21:37 pražského času se každou hodinu obnoví dynamické rezervace.
iSport aktualizuje dnešek a zítřek, zbývající dny se přebírají z ranního výhledu.
Štěpánka a Sokolovna využijí dny, které aktuálně nabízí tabulka provozovatele.
V režimu `--lanes-only` zůstanou v platnosti kalendáře, PDF a provozní doby
z úplné aktualizace. Její datum `daily_at` musí být dnešní. Čas posledního
sestavení je v `generated_at`. Otevřená stránka kontroluje nová data po 15 minutách.

Karta rozlišuje potvrzení konkrétního dne, běžný rozvrh a neověřené údaje.
Otazník označuje neznámou dostupnost. U čtyř dynamických rozpisů ukládá
`lane_history` nejvýše jeden počet drah za hodinu při otevřeném bazénu, za 56 dní.
V Podrobnostech jsou jednotlivá měření a až tři hodiny s nejvyšším průměrem
pro vybraný den týdne. Každá potřebuje tři různé dny s údaji. Jičín porovnává
dráhy bez rezervace. Skutečná návštěvnost se neměří.

## Kontrola zveřejněných dat

Workflow `watchdog.yml` ověřuje veřejná data po každém úspěšném nasazení
a v 09:47, 13:47 a 19:47. Rozhoduje skutečný čas kontroly v pásmu Europe/Prague.
Do 09:47 přijímá i platný snímek z předchozího dne. Od 09:47 vyžaduje dnešní
data a do 22:00 kontroluje také stáří rozpisu drah (nejvýše tři hodiny).
Nedostupná či neplatná data hlásí kdykoli. Po úspěšné kontrole automaticky
uzavře příslušné hlášení. Při celkovém výpadku GitHub Actions se kontrola nespustí.

Úplná aktualizace označí k ověření datované hodiny mimo 05:00–23:00, součet pod
30 minut či nad 17 hodin, změnu mezi zavřeno a otevřeno nebo posun začátku či
konce alespoň o čtyři hodiny proti předchozím údajům stejného data.
Výjimky mohou být oprávněné. Kontrola oznámí podezření bez přepsání hodnot.

## Instalace a provoz bez připojení

V Chrome na Androidu zvolte Instalovat aplikaci nebo Přidat na plochu,
v Safari na iPhonu Sdílet → Přidat na plochu. Po prvním úspěšném načtení
online uloží prohlížeč stránky i poslední snímek. Uloženou kopii označuje
hlášení Offline. Vymazáním dat webu se kopie odstraní.
Ikony pro Pages vytváří `python scripts/icons.py _site`. Test
`node tests/offline.cjs` používá připravenou složku `_site` nebo `SITE_URL`.

## Mimořádný provoz

Ověřené výjimky pro konkrétní datum patří do `date_hours` v konfiguraci
bazénu. Klíčem je datum v Europe/Prague ve formátu `YYYY-MM-DD`, hodnotou
seznam intervalů nebo `[]` pro zavřeno. Výjimka platí ve všech sedmi záložkách
a při výpočtu dostupnosti drah. Jinak aktualizace zkouší rozpoznat datovaná
oznámení na oficiálních stránkách pro následujících sedm dní včetně dneška. Jednoznačné hodiny
nebo celodenní uzavření mají přednost před týdenním rozvrhem. Rozpoznaná,
ale nejednoznačná změna se zobrazí jako nepotvrzená a volné dráhy se neodhadují.
Když se žádná výjimka nerozpozná, zobrazí se běžný rozvrh.

Při úplné aktualizaci se pro všech sedm dní hledají také tyto podklady.

- Jablonec – plakáty z aktualit bazénu, pouze sloupec Bazén.
- Jičín – tabulka Aqua centra a přestávka kondičního plavání na druhé straně aktuálního
  [Sport Plus](https://www.sport-jicin.cz/sport-plus). Mezi poslední a první obnovenou lekcí se
  vynechá pouze blok 06:00–08:00. Tabulka má přednost.
- Výšinka – vánoční plakát pro veřejnost z aktuality bazénu má přednost před
  kalendářem. U prosincových a lednových řádků bez roku se vychází z data
  nahrání plakátu v listopadu nebo prosinci.
- Štěpánka a Sokolovna – společný plakát na stránkách bazénů a texty
  aktualit včetně částečných uzavírek 25m bazénu kvůli závodům.
- Hloubětín – datované plakáty na webu a články v sekci Omezení.

Rozpoznané údaje a odkazy se ukládají do `official_notices`. Pokud odpovídají
zobrazeným hodinám, najdete zdroj v Podrobnostech. Ověřená `date_hours`
mají nadále přednost. Nečitelné obrázky, nestandardní formáty a neznámé
formulace mohou uniknout rozpoznání. Při rozporu čitelných podkladů bez
ověřené výjimky aplikace označí provoz za nepotvrzený.

Na Štěpánce platí pro 25m bazén kvůli závodům 12. 12. 2026 zavřeno a
13. 12. 2026 otevřeno od 15:00 podle [oznámení provozovatele](https://stepanka.bazenmb.cz/zavody-12-13-12-2026/).

Vánoce 2026 se načítají bez ručních výjimek. Tři příklady ilustrují pravidla pro zvláštní případy.

- Jičín 22. 12. otevřeno 14:00–21:00. Podle [Sport Plus, str. 2](https://www.sport-jicin.cz/images/dokumenty/sport-plus/sport-plus-2026-12.pdf#page=2)
  končí kondiční plavání 18. 12. a vrací se 5. 1. Vánoční tabulka začíná až 23. 12.
- Výšinka 23. 12. otevřeno 14:00–20:00. [Vánoční oznámení](https://www.sportturnov.cz/vanocni-oteviraci-doba-v-bazenu-vysinka/)
  má přednost před ranním blokem v kalendáři skupin.
- Hloubětín 31. 12. otevřeno 06:00–14:00. Chybný měsíc se opraví jen tehdy, když oba sousední řádky vymezí jediný den a souhlasí číslo dne, rok i den v týdnu.

Ostatní sváteční hodiny včetně [Jablonce](https://www.sportjablonec.cz/cs/bazen/aktuality/oteviraci-doba-o-vanocnich-prazdninach-2026)
se načítají z kalendářů a oznámení provozovatelů.

Jičín načítá obě plavecké dráhy přímo z veřejného rozpisu iSport na sedm dní.
Počet drah bez zapsané rezervace nezaručuje dostupnost pro veřejnost.
Rezervace probíhají telefonicky. Provozní doba má přednost před rozpisem rezervací.

Jablonec načítá osm drah z [iSportu](https://sportjablonec.isportsystem.cz/?op=tab-id-20).
Do počtu volných drah se započítávají pouze úseky označené „Vyhrazeno pro veřejnost“.

Hloubětín při úplné aktualizaci hledá PDF na [stránce provozovatele](https://www.bazenhloubetin.eu/navstevni-doba/vnitrni-bazen/).
Z aktuální tabulky přečte dny, čtvrthodiny, čísla šesti drah a barvu polí
označených „Veřejnost“. V datech se ukládá adresa PDF a jeho SHA-256 pro
kontrolu původu. Nový odkaz i změna obsahu na stejné adrese se projeví
při příštím načtení. Pokud nelze jednoznačně určit PDF nebo přečíst tabulku,
počty se nezobrazí. Při mimořádné provozní době se běžný plán nepoužije.
[Vánoční oznámení](https://www.bazenhloubetin.eu/wp-content/uploads/2026/12/post-10-768x768.jpg)
uvádí mezi 30. prosincem a 1. lednem čtvrtek „31. 01. 2026“. Podle pořadí
a dne v týdnu je provoz 6–14 přiřazen k 31. prosinci 2026.

## Upozornění na nečitelné dokumenty

Při úplné aktualizaci na `main` kontroluje úloha `document-alerts` rozpoznané plakáty,
PDF Sport Plus a týdenní PDF drah v Hloubětíně. Hlásí chyby stažení a čtení,
nerozpoznaný rozpis a chybějící řádek sledovaného týdne uvnitř rozpoznaného
období. Běžné vydání Sport Plus bez mimořádného rozpisu může být v pořádku.
Samostatný plakát sauny v Jablonci se vynechá.

GitHub Actions založí pro bazén a typ dokumentu jeden úkol v
[Issues](https://github.com/willa1709-ops/poolstat/issues) a přiřadí ho vlastníkovi
repozitáře. Obsahuje důvod, zdroj a odkaz na běh. Změnu závady zapíše do stejného
úkolu. Po úspěšné aktualizaci bez daného hlášení ho uzavře. Doručení e-mailu
závisí na nastavení GitHub Notifications. Další zájemci mohou zapnout
Watch → Custom → Issues. Kontrola nemá právo zapisovat do kódu a běží odděleně
od nasazení. Při hlášení se v 08:17 zopakuje i jinak úplná ranní aktualizace.

Změna, po které zdroj nadále poskytuje věrohodné, ale nesprávné hodnoty,
nebo zcela zmizí odkaz na sezónní oznámení, může zůstat bez upozornění.

## Místní ověření

Pro obrázky a PDF nainstalujte Tesseract s anglickými daty a pdftotext
(balíčky tesseract-ocr, tesseract-ocr-eng a poppler-utils).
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

Produkční režim použijete přidáním `--allow-missing-lanes` ke generátoru
a validaci živého snímku.

## Automatická údržba

[Poolstat maintenance](https://github.com/willa1709-ops/poolstat/actions/workflows/maintenance.yml)
kontroluje stav po bězích aktualizace a monitoru na main a v 10:23 a 18:23
pražského času. Ruční běh má ve výchozím stavu zapnutou simulaci bez API.
Pro vypnutí vyberte v Actions u tohoto workflow **Disable workflow**.

- Při jednom běhu posoudí nejvýše jeden otevřený Issue vlastníka či monitoru
  nebo dvě po sobě jdoucí selhání stejného kroku aktualizace. Opakování stejného
  incidentu během měsíce i návrhy s dosud existující větví vynechá.
- GPT-5.4 obdrží popis problému a vybrané veřejné zdrojové soubory. Vysvětlení
  je v souhrnu běhu. Bez doložené opravy se PR nevytváří. Návrh nemůže měnit
  workflow, testy, závislosti ani data. Ověření probíhá odděleně bez klíče.
  Úspěšný návrh dostane větev maintenance/ a koncept PR pro ruční revizi.
  Pokud GitHub nedovolí PR, souhrn odkáže na porovnání větve.
- Před každým pokusem rezervuje 0,50 USD ve větvi poolstat-maintenance-budget.
  Nejvýše 10 rezervací za kalendářní měsíc UTC včetně neúspěšných. Větev
  nemažte ani nepřepisujte. Výpočet vychází ze standardní ceny GPT-5.4
  2,50/15 USD za milion vstupních/výstupních tokenů, maximálně 8 000 na výstupu.
  Při změně cen aktualizujte kontrolu v .github/maintenance.py. Rozpočet
  nezahrnuje samostatnou ruční AI review, jiné klienty API ani GitHub Actions.
- Sloučení zůstává na správci. Hlášení monitorů se uzavírají po ověření
  obnovy. Ostatní Issues uzavírá vlastník. Po vyřízení návrhu smažte jeho větev.
