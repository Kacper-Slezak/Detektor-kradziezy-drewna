# Bez internetu

W lesie często nie ma zasięgu. Aplikacja jest PWA, więc jej pliki są w telefonie, a do tego pamięta ostatnie dane z serwera. Bez internetu leśniczy widzi więc mapę z czujnikami z ostatniego połączenia.

## Co widać

- aplikacja otwiera się od razu na mapie, bez ekranu logowania, jako ta sama osoba co ostatnio
- nad mapą jest żółty pasek „Brak internetu. Dane z 1.12.2026, 13:05.”, czyli kiedy lista przyszła z serwera ostatni raz
- pinezki, stany i bateria są z tamtej chwili. Nowych alarmów w tym czasie nie widać
- gdy wróci internet, przy najbliższym odświeżeniu (co 20 s) pasek znika, a mapa pokazuje aktualne dane
- gdy na tym telefonie nikt wcześniej nie był zalogowany albo lista nie zdążyła się zapisać, jest ekran logowania albo komunikat „Brak połączenia z serwerem”, jak dotąd

Lista alarmów i panel wydań bez internetu pokazują błąd połączenia, jak dotąd.

## Co jest zapisane w telefonie

| Klucz w `localStorage` | Co | Kiedy się zmienia |
|---|---|---|
| `offline.user` | zalogowany użytkownik (login, imię, rola, leśnictwo) | po zalogowaniu i przy każdym wejściu |
| `offline.sensors` | ostatnia lista czujników, login właściciela i godzina | przy każdym udanym pobraniu mapy |

- token logowania jest tam, gdzie był (`token`). Bez internetu nie da się go sprawdzić, więc aplikacja ufa mu do pierwszego połączenia. Po starcie bez internetu sprawdza go ponownie, gdy telefon złapie sieć (zdarzenie `online`), i co 30 s. Jeśli backend odpowie `401`, pokaże się logowanie, a jeśli token jest dobry, aplikacja bierze świeże dane użytkownika z serwera
- **Wyloguj** i wygasła sesja (`401`) kasują oba klucze, żeby następna osoba na tym telefonie nie widziała cudzych czujników
- lista innej osoby nigdy się nie pokaże: przy odczycie sprawdzany jest login

**Brak internetu** to brak odpowiedzi serwera: `fetch` rzuca `TypeError` albo serwer pośredniczący (Caddy) odpowiada `502`, `503` lub `504`. Każda inna odpowiedź (np. `401`, `500`) znaczy, że serwer jest, więc pokazuje się zwykły błąd. Inny wyjątek (np. błąd w naszym kodzie) też nie jest brakiem internetu.

Gdy pamięć telefonu jest pełna albo przeglądarka blokuje `localStorage`, zapis się nie udaje, ale aplikacja działa dalej, tylko bez kopii na brak internetu.

## Jak sprawdzić

Na mocku się nie da, bo mock działa w przeglądarce i nigdy nie traci połączenia. Potrzebny jest backend ([testowanie.md](../testowanie.md)).

1. `npm.cmd run build`, potem `npm.cmd run preview` (wersja z service workerem, jak na telefonie)
2. zaloguj się jako leśniczy i poczekaj, aż mapa się wczyta
3. DevTools (F12) → **Network** → **Offline**, potem odśwież stronę: mapa z żółtym paskiem
4. wyłącz **Offline**: po najwyżej 20 s pasek znika

## Technicznie

- `src/lib/offline.ts`: zapis i odczyt, `isOffline(err)`, `clearOffline()`
- `src/App.tsx`: przy starcie bez internetu bierze użytkownika z telefonu
- `src/pages/MapPage.tsx`: zapisuje listę po każdym pobraniu, bez internetu pokazuje zapisaną i pasek

## Dalej

- montaż i przeniesienie bez internetu: zapis w kolejce w telefonie i wysłanie, gdy wróci zasięg
- dłuższe szukanie pozycji GPS bez internetu (bez pomocy z sieci telefon łapie ją wolniej)
