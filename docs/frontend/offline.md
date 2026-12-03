# Bez internetu

W lesie często nie ma zasięgu. Aplikacja jest PWA, więc jej pliki są w telefonie, a do tego pamięta ostatnie dane z serwera. Bez internetu leśniczy widzi więc mapę z czujnikami z ostatniego połączenia.

## Co widać

- aplikacja otwiera się od razu na mapie, bez ekranu logowania, jako ta sama osoba co ostatnio
- nad mapą jest żółty pasek „Brak internetu. Dane z 1.12.2026, 13:05.”, czyli kiedy lista przyszła z serwera ostatni raz
- pinezki, stany i bateria są z tamtej chwili. Nowych alarmów w tym czasie nie widać
- gdy wróci internet, przy najbliższym odświeżeniu (co 20 s) pasek znika, a mapa pokazuje aktualne dane
- gdy na tym telefonie nikt wcześniej nie był zalogowany albo lista nie zdążyła się zapisać, jest ekran logowania albo komunikat „Brak połączenia z serwerem”, jak dotąd

Lista alarmów i panel wydań bez internetu pokazują błąd połączenia, jak dotąd.

## Montaż i przeniesienie bez internetu

Leśniczy montuje albo przenosi czujnik tak samo jak z internetem. Gdy serwer nie odpowiada:

- formularz pokazuje uwagę „Brak internetu: zapis zostanie w telefonie i wyśle się sam, gdy wróci zasięg”
- szukanie pozycji GPS trwa do 60 s zamiast 20 s, bo bez internetu telefon nie dostaje pomocy z sieci (A-GPS) i łapie pozycję wolniej
- po **Zapisz** zmiana trafia do kolejki w telefonie, a nad mapą pojawia się komunikat „Zapisano w telefonie: …”
- pinezka od razu stoi w nowym miejscu. Jest półprzezroczysta, z przerywaną obwódką, a w dymku ma dopisek „Czeka na wysłanie”
- żółty pasek „1 zmiana czeka na wysłanie” mówi, ile zmian jeszcze nie doszło

Kolejka wysyła się sama przy starcie aplikacji, gdy telefon złapie sieć (zdarzenie `online`) i co 20 s. Po wysłaniu pojawia się „Wysłano 1 zapisaną zmianę”, a mapa pobiera się od nowa.

- jeden czujnik ma w kolejce tylko jeden wpis. Drugie przeniesienie zastępuje pierwsze
- `401` (wygasła sesja): zmiany czekają do ponownego zalogowania tej samej osoby
- inna odmowa serwera, np. `403` (czujnik przeszedł do innego leśnictwa) albo `404`: nad mapą jest czerwona karta z powodem i przyciskami **Spróbuj ponownie** i **Odrzuć**. Taka zmiana nie wysyła się sama, dopóki leśniczy nie zdecyduje. Pinezka wraca wtedy na miejsce zapisane na serwerze
- **Wyloguj** z niewysłanymi zmianami najpierw ostrzega, że przepadną (**Wyloguj mimo to** albo **Anuluj**)

## Co jest zapisane w telefonie

| Klucz w `localStorage` | Co | Kiedy się zmienia |
|---|---|---|
| `offline.user` | zalogowany użytkownik (login, imię, rola, leśnictwo) | po zalogowaniu i przy każdym wejściu |
| `offline.sensors` | ostatnia lista czujników, login właściciela i godzina | przy każdym udanym pobraniu mapy |
| `offline.outbox` | montaże i przeniesienia czekające na wysłanie: login, czujnik, nazwa, pozycja, godzina, ewentualnie powód odmowy | po zapisie bez internetu, po wysłaniu, po **Odrzuć** |

- token logowania jest tam, gdzie był (`token`). Bez internetu nie da się go sprawdzić, więc aplikacja ufa mu do pierwszego połączenia. Po starcie bez internetu sprawdza go ponownie, gdy telefon złapie sieć (zdarzenie `online`), i co 30 s. Jeśli backend odpowie `401`, pokaże się logowanie, a jeśli token jest dobry, aplikacja bierze świeże dane użytkownika z serwera
- **Wyloguj** i wygasła sesja (`401`) kasują `offline.user` i `offline.sensors`, żeby następna osoba na tym telefonie nie widziała cudzych czujników
- `offline.outbox` kasuje tylko **Wyloguj** (po ostrzeżeniu). Wygasła sesja go nie rusza, żeby zmiany doszły po ponownym zalogowaniu
- lista i kolejka innej osoby nigdy się nie pokażą: przy odczycie sprawdzany jest login

**Brak internetu** to brak odpowiedzi serwera: `fetch` rzuca `TypeError` albo serwer pośredniczący (Caddy) odpowiada `502`, `503` lub `504`. Każda inna odpowiedź (np. `401`, `500`) znaczy, że serwer jest, więc pokazuje się zwykły błąd. Inny wyjątek (np. błąd w naszym kodzie) też nie jest brakiem internetu.

Gdy pamięć telefonu jest pełna albo przeglądarka blokuje `localStorage`, zapis się nie udaje, ale aplikacja działa dalej, tylko bez kopii na brak internetu.

## Jak sprawdzić

Na mocku się nie da, bo mock działa w przeglądarce i nigdy nie traci połączenia. Potrzebny jest backend ([testowanie.md](../testowanie.md)).

1. `npm.cmd run build`, potem `npm.cmd run preview` (wersja z service workerem, jak na telefonie)
2. zaloguj się jako leśniczy i poczekaj, aż mapa się wczyta
3. DevTools (F12) → **Network** → **Offline**, potem odśwież stronę: mapa z żółtym paskiem
4. wyłącz **Offline**: po najwyżej 20 s pasek znika

Kolejka:

1. przy włączonym **Offline** przenieś czujnik (**Przenieś czujnik** w dymku pinezki)
2. pinezka stoi w nowym miejscu, półprzezroczysta, a nad mapą jest „1 zmiana czeka na wysłanie”
3. wyłącz **Offline**: najwyżej po 20 s pojawia się „Wysłano 1 zapisaną zmianę”, a pinezka wraca do zwykłego wyglądu

Z backendem w Dockerze zamiast **Offline** można też zatrzymać API: `docker compose stop web`, potem `docker compose start web`.

## Technicznie

- `src/lib/offline.ts`: zapis i odczyt, `isOffline(err)`, `clearOffline()`
- `src/App.tsx`: przy starcie bez internetu bierze użytkownika z telefonu
- `src/pages/MapPage.tsx`: zapisuje listę po każdym pobraniu, bez internetu pokazuje zapisaną i pasek. Prowadzi też kolejkę: nakłada czekające zmiany na mapę, wysyła je, pokazuje odmowy i ostrzega przy wylogowaniu
- `src/lib/outbox.ts`: kolejka (`queueMount`, `queuedMounts`, `dropMount`, `retryMount`, `clearOutbox`), `withQueued()` nakłada zmiany na listę czujników, a `sendQueued()` wysyła je po kolei
- `src/components/MountSensorForm.tsx`: gdy zapis nie dojdzie do serwera, oddaje zmianę stronie (`onQueued`). Przy `offline` daje GPS-owi 60 s
- `src/components/SensorMap.tsx`: pinezki z `pendingIds` są półprzezroczyste i mają dopisek
