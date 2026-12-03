# Montaż czujnika

Admin dodaje czujnik w panelu (bez lokalizacji), a leśniczy montuje go na miejscu: staje przy składzie, nadaje nazwę i zapisuje pozycję z GPS telefonu albo wskazuje miejsce na mapie. Od tej chwili czujnik ma pinezkę na mapie.

## Jak to wygląda

1. w legendzie mapy jest napis „1 czujnik czeka na montaż”, a pod nim przycisk **Zamontuj** (tylko leśniczy, nadleśniczy widzi sam napis)
2. z boku wysuwa się panel **Montaż czujnika**:
   - **Czujnik**: czujniki swojego leśnictwa bez lokalizacji. Gdy jest jeden, jest od razu wybrany. Gdy admin nadał już nazwę, wpisuje się w pole **Nazwa**
   - **Nazwa**: wymagana, do 100 znaków, np. „Skład przy drodze 5”
   - **Pobierz pozycję**: telefon pyta o zgodę na lokalizację, potem widać współrzędne i dokładność, np. `50.06123, 19.95123 · ±8 m`. Przycisk zmienia się na **Pobierz ponownie**
   - przy dokładności gorszej niż **50 m** pojawia się ostrzeżenie „Słaba dokładność, spróbuj ponownie na otwartym terenie”. Zapisać i tak można
   - **Wskaż na mapie**: zamiast GPS-u, opis niżej w „Wskazanie na mapie”
   - **Zapisz** jest aktywny, gdy jest wybrany czujnik, nazwa i pozycja
3. po zapisaniu panel się zamyka, nad mapą pojawia się „Zamontowano: Skład przy drodze 5”, a mapa od razu pobiera czujniki na nowo
4. nowa pinezka jest pomarańczowa („Bez kontaktu”), dopóki czujnik nic nie wyśle. Po pierwszej ramce robi się zielona

Przyciski i pola mają ok. 48 px wysokości, żeby dało się trafić kciukiem w terenie.

## Przeniesienie czujnika

Gdy drewno zostało wywiezione, a czujnik trafia na inny skład, leśniczy przenosi go tak samo jak przy montażu:

1. stuknięcie pinezki, w dymku przycisk **Przenieś czujnik** (tylko leśniczy)
2. wysuwa się panel **Przeniesienie czujnika**, ten sam formularz co przy montażu:
   - czujnik jest już wybrany, a jego nazwa wpisana. Można ją przy okazji zmienić, np. na nazwę nowego składu
   - nad przyciskiem GPS widać **Obecna pozycja: 50.05980, 19.96050**, czyli to, co zostanie nadpisane
   - **Pobierz pozycję** przy nowym składzie, potem **Zapisz nową pozycję**
3. nad mapą pojawia się „Przeniesiono: Skład przy paśniku”, a pinezka od razu przeskakuje w nowe miejsce

Przeniesienie nie zmienia stanu czujnika: alarm, wyciszenie i historia zostają przy nim.

## Wskazanie na mapie

Gdy GPS jest słaby (gęsty las) albo trzeba poprawić pozycję z biura, leśniczy wskazuje miejsce sam:

1. w formularzu montażu albo przeniesienia **Wskaż na mapie**
2. w panelu pojawia się mała mapa z czerwonym krzyżykiem na środku i podpowiedzią „Przesuń mapę, aż skład będzie pod krzyżykiem.” Mapę przesuwa się palcem, myszką albo strzałkami
3. **Tu** zapisuje miejsce pod krzyżykiem: pod spodem widać np. `50.06123, 19.95123 · wskazane na mapie` (zamiast „±8 m”). **Anuluj** zostawia poprzednią pozycję
4. przy dużym oddaleniu (przybliżenie mniejsze niż 15, np. cała Polska) **Tu** jest nieaktywne, a pod mapą jest „Przybliż mapę, żeby wskazać skład.” Nie da się postawić czujnika „gdzieś w Polsce” przypadkiem

### Wpisanie współrzędnych

Pod mapą jest pole **Albo wpisz współrzędne**. Przydaje się bez internetu, kiedy mapa jest szara, a leśniczy ma współrzędne z innej aplikacji z mapami offline (np. mapy.cz) albo z dokumentów:

1. wpisz albo wklej współrzędne i **Pokaż** (albo Enter)
2. mapa przeskakuje tak, że to miejsce jest pod krzyżykiem
3. **Tu**, jak przy zwykłym wskazaniu

Przyjmowane zapisy (`src/lib/coords.ts`):

| Przykład | Uwagi |
|---|---|
| `50.0647, 19.9450` | szerokość, potem długość |
| `50,0647 19,945` | przecinek dziesiętny, oddzielone spacją |
| `50.0647N, 19.9450E` | jak kopiuje mapy.cz |
| `N 50.0647 E 19.945`, `50.0647° N, 19.945° E` | litery przed albo po, ze stopniami lub bez |
| `19.945E, 50.0647N` | litery mówią, która liczba jest która |
| `19.945, 50.0647` | bez liter: kolejność odwrócona, jeśli tylko tak wypada w Polsce |

- stopnie z minutami (`50°3'52.9"N`) nie są przyjmowane, pojawia się „Nie rozumiem tych współrzędnych…”
- miejsce poza Polską (szerokość 49–55°, długość 14–24,2°) daje „Te współrzędne są poza Polską…”, bo to prawie zawsze literówka

Mapa zaczyna od najlepszego miejsca, jakie znamy:

| Kolejność | Skąd |
|---|---|
| 1 | pozycja wybrana przed chwilą (GPS albo wcześniejsze wskazanie): można ją poprawić o kilka metrów |
| 2 | obecna pozycja przenoszonego czujnika |
| 3 | środek czujników na mapie, czyli leśnictwa leśniczego |
| 4 | cała Polska, gdy w leśnictwie nie ma jeszcze żadnej pinezki |

- przy wskazanym miejscu nie ma ostrzeżenia o dokładności, bo leśniczy sam widzi, gdzie stawia krzyżyk
- mapa potrzebuje internetu (kafelki OpenStreetMap). Bez internetu jest szara: zostaje GPS albo wpisanie współrzędnych
- backend dostaje to samo co z GPS-u (`lat`, `lon`), nie wie, skąd pochodzi pozycja

## Gdy nie ma pozycji

| Komunikat | Przyczyna |
|---|---|
| Brak zgody na lokalizację… | użytkownik odmówił. Zgodę przywraca się w przeglądarce: kłódka przy adresie → Uprawnienia → Lokalizacja |
| Nie udało się ustalić pozycji… | brak sygnału GPS albo wyłączona lokalizacja w telefonie |
| Szukanie pozycji trwało za długo… | nie ma pozycji po 20 s, a bez internetu po 60 s (np. gęsty las); można spróbować ponownie |
| Lokalizacja działa tylko na stronie https | strona otwarta przez `http://` z adresem IP |
| Ta przeglądarka nie podaje lokalizacji | bardzo stara przeglądarka |

## Dane

`PUT /sensors/{id}/mount` z `{ "name", "lat", "lon" }` ([api.md, sekcja 2](../backend/api.md#put-apiv1sensorsidmount)). Lista czujników do montażu to czujniki z mapy bez lokalizacji, więc nie ma osobnego zapytania.

Przeniesienie to ten sam endpoint: ponowny montaż czujnika, który ma już lokalizację, nadpisuje nazwę i pozycję. Backend zapisuje w logu „przeniósł” zamiast „zamontował”.

- montuje i przenosi tylko **leśniczy** i tylko czujnik swojego leśnictwa. Nadleśniczy i cudzy czujnik dostają `403`
- po montażu czujnik jest włączony (`active: true`), ma stan `silent`, dopóki nie wyśle pierwszej ramki
- na mocku (`VITE_USE_MOCK=true`) czeka na montaż po jednym czujniku w Dąbrowie (`blazej`) i w Olszynach (`nowy.lesniczy`)

## Technicznie

- `src/lib/geolocation.ts`: `getPosition()` opakowuje `navigator.geolocation`. Prosi o prawdziwy GPS (`enableHighAccuracy`), zawsze o świeżą pozycję, czeka do 20 s (bez internetu do 60 s, zob. [offline.md](offline.md)). Błędy zwraca jako kody, a teksty są w `mount.errors.*` (pl/en)
- `src/components/MountSensorForm.tsx`: formularz, `MapPage` otwiera go w panelu bocznym. Z `moving` dostaje jeden czujnik, pokazuje jego obecną pozycję i ma przycisk „Zapisz nową pozycję”. Z `near` dostaje środek leśnictwa, od którego startuje mapa do wskazania
- `src/components/PickLocationMap.tsx`: mała mapa z krzyżykiem; **Tu** oddaje środek mapy
- `src/lib/map-tiles.ts`: kafelki OpenStreetMap i widok Polski, wspólne dla obu map
- `src/components/SensorMap.tsx`: przycisk **Przenieś czujnik** w dymku jest tylko wtedy, gdy strona poda `onMove`. `MapPage` podaje go tylko leśniczemu

## Dalej
- montaż i przeniesienie bez internetu: zapis w kolejce i wysłanie, gdy wróci zasięg
