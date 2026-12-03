# Raporty

Podsumowanie wybranego okresu dla nadleśniczego: ile było alarmów i wydań, które czujniki alarmowały najczęściej, jak alarmy rozkładały się w tygodniach. Do tego plik CSV do Excela. Dane daje backend ([api.md](../backend/api.md), sekcja 5).

## Gdzie

| Kto | Gdzie |
|---|---|
| nadleśniczy | przycisk **Raporty** w górnym menu, obok Mapy, Alarmów i Wydań. Adres `/reports` |
| admin | pozycja **Raporty** w menu panelu |
| leśniczy | nigdzie. Backend dałby `403`, a adres `/reports` otwiera u niego mapę |

## Okres

- szybki wybór: **7 dni**, **30 dni** (domyślnie), **Ten miesiąc**, **Ten kwartał**, **Ten rok**. Każdy kończy się dzisiaj
- albo własny okres w polach **Od** i **Do**. Wtedy żaden szybki przycisk nie jest zaznaczony
- oba dni wliczają się do okresu. Backend liczy dni w czasie polskim (alarm z 00:30 1 grudnia należy do 1 grudnia), o czym mówi podpis pod datami
- zanim zapytanie pójdzie do backendu, strona sprawdza okres: puste pole („Wybierz obie daty.”), **Do** przed **Od** albo ponad 366 dni. Wtedy pokazuje komunikat i niczego nie wysyła
- przy zmianie okresu stare liczby zostają, ale są przyciemnione, dopóki nie przyjdą nowe

## Co widać

1. **Kafelki**
   - **Alarmy**: wszystkie z okresu, pod spodem kradzież, fałszywe i bez odpowiedzi
   - **Wydania drewna**: rozpoczęte w okresie
   - **Czujniki na mapie**: zamontowane teraz, pod spodem bez kontaktu i ze słabą baterią (poniżej 20%). To stan **na teraz**, nie na okres. Zarchiwizowane się nie liczą
2. **Alarmy w tygodniach**: słupek na każdy tydzień ISO okresu, także pusty
   - na dole czerwona część to kradzieże, nad nią szara część to inne alarmy. Legenda jest nad wykresem
   - pod słupkami data poniedziałku. Przy wielu tygodniach (np. cały rok) co kilka tygodni, żeby się nie nakładały
   - po najechaniu na słupek: „Tydzień 12.10–18.10: alarmy 4, w tym kradzież 1”
   - **Pokaż jako tabelę** rozwija te same liczby w tabeli. Z niej korzystają też czytniki ekranu, bo słupki są dla nich ukryte
   - bez alarmów zamiast wykresu jest „Brak alarmów w tym okresie.”
3. **Czujniki**: tabela od najwięcej alarmów, z kolumnami alarmy, kradzież, fałszywe i wydania. Są w niej zamontowane czujniki oraz te, które w okresie miały alarm albo wydanie, także zarchiwizowane
   - u nadleśniczego przy każdym czujniku jest przycisk z pinezką, który otwiera mapę na tym czujniku (adres `/sensors/<id>`, jak z pusha). Zarchiwizowanego na mapie nie ma, więc pojawi się komunikat, że go nie ma
   - admin nie ma mapy, więc u niego tego przycisku nie ma

## CSV

**Pobierz CSV** pobiera alarmy i wydania z okresu w jednej tabeli, np. `raport-2026-10-01_2026-12-02.csv`. Plik jest w UTF-8 z BOM, z separatorem `;`, więc polski Excel otwiera go od razu z dobrymi polskimi znakami. Kolumny opisuje api.md.

Zwykły link by nie zadziałał, bo nie wyśle tokena. Strona pobiera plik zapytaniem z tokenem (`apiDownload` w `src/api/client.ts`) i zapisuje go przez tymczasowy link `blob:`. Nazwa pliku przychodzi z nagłówka `Content-Disposition`.

## Mock

Mock liczy raport z tych samych przykładowych alarmów i wydań co reszta aplikacji (`mockReportSummary`, `mockReportCsv` w `src/api/mock.ts`). Przykładowe alarmy są z 14–16 października 2026, więc widać je w **Ten kwartał** albo **Ten rok**, a w **30 dni** już nie. CSV z mocka ma mniej kolumn niż z backendu.

## Technicznie

- `src/api/reports.ts`: `getReportSummary(period)`, `getReportCsv(period)`; typy `ReportSummary` itd. w `src/api/types.ts`
- `src/lib/report-period.ts`: szybkie okresy, sprawdzenie okresu, dni tygodnia ISO do podpisów
- `src/pages/ReportsPage.tsx`: strona. `title` pokazuje nagłówek (panel admina), a `onOpenSensor` dodaje przyciski mapy (nadleśniczy)
- `src/lib/route.ts`: adres `/reports`
- `src/pages/MapPage.tsx`: przycisk w górnym menu tylko dla nadleśniczego; `src/components/AdminLayout.tsx`: pozycja w menu panelu
