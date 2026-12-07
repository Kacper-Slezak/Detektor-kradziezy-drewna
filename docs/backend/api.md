# API backendu – kontrakt dla frontendu

> v2, po review Agaty (PR #20). Nazwy ścieżek i pól po angielsku (tak jak w kodzie), opisy po polsku.
> Na żywo, gdy backend chodzi: dokumentacja Swagger pod `http://localhost:8000/docs`.

## Model w skrócie

- **Jeden czujnik = jedno miejsce składowania drewna** (kilka mygieł przy drodze). Czujnik działa obszarowo, więc nie przypisujemy go do konkretnej mygły.
- **Na mapie są tylko czujniki.** Pozycję zapisujemy przy montażu z GPS telefonu leśniczego.
- **Wydanie drewna = wyciszenie czujnika** na czas wywozu. Leśniczy potwierdza wydanie w apce, czujnik w tym oknie nie generuje alarmów, a po jego końcu wraca do pracy.

## Ogólne zasady

- **Adres lokalnie:** `http://localhost:8000`, wszystkie ścieżki z prefiksem `/api/v1`
- **Format:** JSON, czas w UTC (`2026-10-16T10:25:00Z`), współrzędne jako `lat` / `lon` 
- **Logowanie:** po `POST /auth/login` każde zapytanie wysyła nagłówek `Authorization: Bearer <token>`
- **Odświeżanie:** apka odpytuje listy co kilkadziesiąt sekund, bez WebSocketów. Nowe alarmy i tak przychodzą pushem
- **Role:**
  - `forester` (leśniczy): widzi i obsługuje czujniki swojego leśnictwa, dostaje pushe
  - `district_manager` (nadleśniczy): widzi całe nadleśnictwo i raporty, bez pushy
  - `admin`: zarządza kontami


### Czujnik: ID vs nazwa

- **`id`** to identyfikator czujnika: DevEUI, 16 znaków szesnastkowych (np. `70B3D57ED0051234`). Wpisuje go admin przy rejestracji i nie zmienia się. Backend usuwa spacje, `:` i `-` oraz zamienia litery na wielkie, więc można go przepisać z naklejki.
- **`name`** nadaje leśniczy, np. „Skład przy drodze 5”, i może ją zmieniać.

### Stan czujnika (`state`)

Wylicza go backend przy każdym odczycie (nie jest zapisany w bazie), a frontend tylko koloruje pinezkę. Sprawdzamy w tej kolejności, pierwszy pasujący wygrywa:

| wartość | kiedy |
|---|---|
| `archived` | czujnik zarchiwizowany (wycofany na stałe, tylko historia) |
| `inactive` | czujnik wyłączony w apce albo jeszcze niezamontowany (brak lokalizacji) |
| `alarm` | jest otwarty alarm (bez odpowiedzi leśniczego), także gdy potem zaczęło się wydanie |
| `muted` | trwa wydanie drewna, alarmy wyłączone do `muted_until` |
| `silent` | brak ramki dłużej niż 12 h albo czujnik jeszcze nic nie wysłał (zerwany, rozładowany, poza zasięgiem) |
| `ok` | czuwa, działa, nic się nie dzieje |

`open_alarm_id` i `muted_until` są wypełnione zawsze, gdy jest otwarty alarm albo trwa wydanie, niezależnie od `state`.



### Status alarmu (`status`)

| wartość | znaczenie |
|---|---|
| `new` | czeka na reakcję leśniczego |
| `theft` | leśniczy potwierdził kradzież |
| `false_alarm` | fałszywy alarm |

### Błędy

Każdy błąd ma ten sam kształt:

```json
{ "detail": "Czujnik o id 70B3D57ED0051234 nie istnieje" }
```

| kod | kiedy |
|---|---|
| 400 / 422 | złe dane w zapytaniu (422 zwraca FastAPI z listą błędnych pól) |
| 401 | brak tokena albo wygasł → przekieruj do logowania |
| 403 | brak uprawnień (np. czujnik z cudzego leśnictwa) |
| 404 | nie ma takiego obiektu |
| 409 | konflikt (np. wydanie już trwa, alarm ma już odpowiedź) |

---

## 1. Logowanie i hasło

### `POST /api/v1/auth/login`

```json
// zapytanie
{ "login": "blazej", "password": "tajne123" }
```
 
```json
// 200
{
  "token": "eyJhbGciOi...",
  "expires_at": "2026-10-17T10:25:00Z",
  "user": {
    "id": 3,
    "login": "blazej",
    "full_name": "Błażej Kowalski",
    "role": "forester",
    "range": { "id": 1, "name": "Leśnictwo Dąbrowa" },
    "must_change_password": false
  }
}
```

Złe hasło, nieistniejący login i konto nieaktywne dają ten sam `401` (`"Błędny login lub hasło"`), żeby nie zdradzać, które loginy istnieją.

Po 5 nieudanych próbach dla jednego loginu w ciągu 15 min kolejne próby (także z dobrym hasłem) dostają `429` z nagłówkiem `Retry-After` (sekundy) do końca tego okna. Udane logowanie zeruje licznik. Apka może pokazać `detail` z odpowiedzi ("Za dużo nieudanych prób, spróbuj za … min").

Token jest ważny 24 h i wysyłamy go w nagłówku `Authorization: Bearer <token>`. W Swaggerze (`/docs`) wklej go po kliknięciu **Authorize**. Token przestaje działać, gdy admin dezaktywuje konto.

**Wymuszona zmiana hasła.** Gdy `must_change_password` = `true`, token działa tylko na `/auth/me` i `/auth/change-password`. Pozostałe endpointy zwracają `403` z `"Najpierw zmień hasło"`. Po zmianie hasła ten sam token działa już wszędzie.

### `GET /api/v1/auth/me`

Zwraca zalogowanego użytkownika (ten sam obiekt `user`). Przydaje się po odświeżeniu apki.

### `POST /api/v1/auth/change-password`
 
Zmiana własnego hasła (także wymuszona przy pierwszym logowaniu).
 
```json
// zapytanie
{ "old_password": "Tymczasowe123!", "new_password": "MojeNoweHaslo2026" }
```
 
Odpowiedź `204`. Złe stare hasło → `400`. Nowe hasło takie samo jak stare → `400`. Nowe hasło krótsze niż 8 znaków → `422`. Po zmianie `must_change_password` = `false`.
 


---

## 2. Czujniki (mapa)

Kto co może:

| | leśniczy | nadleśniczy | admin |
|---|---|---|---|
| lista i szczegóły | swoje leśnictwo (cudzy czujnik → `403`) | wszystkie | wszystkie |
| rejestracja (`POST`) | – | – | tak |
| usunięcie (`DELETE`, tylko bez historii) | – | – | tak |
| nazwa, włączenie (`PATCH`) | swoje leśnictwo | – | tak |
| leśnictwo (`PATCH range_id`) | – | – | tak |
| montaż (`PUT .../mount`) | swoje leśnictwo | – | tak (poprawki) |
| wydania: tworzenie i zakończenie | swoje leśnictwo | – | tak (poprawki) |
| wydania: historia (`GET /releases`) | swoje leśnictwo | wszystkie | wszystkie |

### `GET /api/v1/sensors`

Jedna lista dla mapy i dla tabeli w panelu admina. Parametry (opcjonalne): `?state=alarm&range_id=1&unmounted=true&archived=true`

Leśniczy dostaje tylko swoje leśnictwo (leśniczy bez leśnictwa dostaje pustą listę), a nadleśniczy i admin wszystko. `unmounted=true` zwraca czujniki bez lokalizacji (do listy przy montażu). Zarchiwizowanych domyślnie na liście nie ma, `archived=true` zwraca tylko je. Każdy czujnik ma też pola `archived_at`, `archived_by` i `archive_reason` (`null`, dopóki nie jest zarchiwizowany). Nieznany `state` → `422`.
 
```json
// 200
[
  {
    "id": "70B3D57ED0051234",
    "name": "Skład przy drodze 5",
    "lat": 50.0647,
    "lon": 19.9450,
    "range_id": 1,
    "active": true,
    "state": "alarm",
    "battery_pct": 64,
    "last_seen": "2026-10-16T09:58:12Z",
    "muted_until": null,
    "open_alarm_id": 41
  },
  {
    "id": "70B3D57ED0055678",
    "name": "Skład przy szlabanie",
    "lat": 50.0712,
    "lon": 19.9533,
    "range_id": 1,
    "active": true,
    "state": "muted",
    "battery_pct": 91,
    "last_seen": "2026-10-16T10:01:00Z",
    "muted_until": "2026-10-16T18:00:00Z",
    "open_alarm_id": null
  },
  {
    "id": "70B3D57ED0059ABC",
    "name": null,
    "lat": null,
    "lon": null,
    "range_id": 1,
    "active": false,
    "state": "inactive",
    "battery_pct": 100,
    "last_seen": "2026-10-16T08:30:00Z",
    "muted_until": null,
    "open_alarm_id": null
  }
]
```
 
### `GET /api/v1/sensors/{id}`
 
Jeden czujnik, ten sam kształt + 5 ostatnich alarmów i 5 ostatnich wydań (od najnowszych). Brak czujnika → `404`, czujnik z innego leśnictwa → `403`.
 
```json
{
  "id": "70B3D57ED0051234",
  "name": "Skład przy drodze 5",
  "state": "alarm",
  "...": "pozostałe pola jak wyżej",
  "recent_alarms": [
    { "id": 41, "detected_at": "2026-10-16T09:57:40Z", "status": "new", "confidence": 87 }
  ],
  "recent_releases": [
    { "id": 7, "starts_at": "2026-10-15T06:00:00Z", "ends_at": "2026-10-15T14:00:00Z", "carrier": "TransLas", "log_count": 40 }
  ]
}
```
 
### `POST /api/v1/sensors`

Admin rejestruje nowy czujnik (np. po odebraniu partii od hardware). Leśnictwo jest wymagane, nazwa opcjonalna (zwykle nadaje ją leśniczy przy montażu).

```json
// zapytanie
{ "id": "70B3D57ED0051234", "range_id": 1, "name": null }
```

Odpowiedź `201`: czujnik z `active: false`, bez lokalizacji, `state: "inactive"`. Pojawia się na liście `?unmounted=true` leśniczych tego leśnictwa.

- czujnik o tym ID już jest → `409`
- nie ma takiego leśnictwa → `400`
- ID nie ma 16 znaków szesnastkowych → `422`

### `PUT /api/v1/sensors/{id}/mount`
 
Leśniczy montuje czujnik na miejscu: wybiera czujnik z listy, telefon podaje GPS. Po tym czujnik staje się aktywny.
 
```json
// zapytanie
{ "name": "Skład przy drodze 5", "lat": 50.0647, "lon": 19.9450 }
```
 
Odpowiedź `200`: czujnik jak w `GET /api/v1/sensors/{id}` (bez ostatnich alarmów i wydań), z `active: true`. Leśnictwo się nie zmienia: przypisuje je admin przy rejestracji.

- `name` wymagane, 1–100 znaków (spacje na początku i końcu są obcinane); `lat` −90…90, `lon` −180…180
- ponowny montaż (przeniesienie czujnika w inne miejsce) nadpisuje nazwę i lokalizację
- montaż włącza też czujnik wyłączony wcześniej przez `PATCH`
- świeżo zamontowany czujnik, który jeszcze nic nie wysłał, ma stan `silent`; po pierwszej ramce `ok`
- czujnik z innego leśnictwa albo zapytanie od nadleśniczego → `403`, brak czujnika → `404`, złe dane → `422`
 
### `DELETE /api/v1/sensors/{id}`

Tylko admin. Trwale usuwa czujnik, który **nie ma historii**: literówka w DevEUI przy rejestracji, czujnik testowy. Odpowiedź `204`.

- czujnik z alarmami albo wydaniami → `409` z liczbami (`"Czujnik ma historię (alarmy: 4, wydania: 2), więc nie można go usunąć. Zarchiwizuj go zamiast tego (POST /sensors/{id}/archive)."`): alarmy i wydania to ewidencja (raporty nadleśniczego, spory z przewoźnikiem), więc ich nie kasujemy
- **wyłączenie** (`PATCH active=false`) niczego nie usuwa: historia zostaje, a czujnik dalej jest na liście i w raportach; wyłączyć można każdy czujnik
- **archiwizacja** (`POST /sensors/{id}/archive`) to wycofanie na stałe: historia zostaje, ale czujnik znika z mapy i list
- razem z czujnikiem znikają jego surowe ramki (`messages`), które i tak wygasają po 90 dniach
- brak czujnika → `404`, inna rola niż admin → `403`; ID można podać tak jak przy rejestracji (z `:`, małymi literami)

### `PATCH /api/v1/sensors/{id}`
 
Zmiana nazwy, leśnictwa albo włączenie/wyłączenie. Pola, których nie podasz, zostają bez zmian. `"name": null` usuwa nazwę.
 
```json
// zmiana nazwy
{ "name": "Skład przy drodze 5 (nowy)" }
```
 
```json
// wyłączenie, np. skład pusty, czujnik do zdjęcia
{ "active": false }
```
 
```json
// przeniesienie do innego leśnictwa (tylko admin)
{ "range_id": 2 }
```

Odpowiedź `200`: zaktualizowany czujnik. Wyłączony czujnik dalej wysyła heartbeaty (widzimy baterię), ale nie generuje alarmów ani pushy.

- leśniczy zmienia `range_id`, cudzy czujnik albo zapytanie od nadleśniczego → `403`
- nie ma takiego leśnictwa → `400`
- `"range_id": null`, `"active": null` albo pusta nazwa → `422` (leśnictwa nie da się odpiąć)
- czujnik zarchiwizowany → `409` (tak samo `PUT /mount` i `POST /releases`)

### `POST /api/v1/sensors/{id}/archive`

Tylko admin. Wycofuje czujnik **na stałe, bez powrotu**: płytka zniszczona albo zgubiona, miejsce składowania zlikwidowane. Wyłączenie (`PATCH active=false`) to chwilowa pauza, a archiwizacja kończy życie czujnika w systemie.

```json
{ "reason": "Płytka zniszczona przy zrywce" }
```

Odpowiedź `200`: czujnik z `state: "archived"`, `active: false` i wypełnionymi `archived_at`, `archived_by` (login admina) i `archive_reason`. Potem:

- znika z `GET /sensors` (jest tylko w `?archived=true`), z mapy i z liczników stanu w raportach; jego alarmy i wydania zostają w historii i raportach, a `GET /sensors/{id}` dalej działa
- ramki od niego `/ingest` odrzuca z `410` i ostrzeżeniem w logach (niczego nie zapisuje, `last_seen` stoi)
- nie da się go edytować, zamontować ani wydać drewna (`409`), a ponowne `POST /sensors` z tym samym DevEUI też daje `409`
- nie ma endpointu przywracania

Błędy: otwarty alarm bez odpowiedzi → `409` (najpierw trzeba go obsłużyć), już zarchiwizowany → `409`, pusty powód → `422`, brak czujnika → `404`, inna rola niż admin → `403`.

### `POST /api/v1/sensors/{id}/reset-boot`

Tylko admin. Po wymianie płytki albo skasowaniu jej pamięci numer uruchomienia (`boot_id`) zaczyna od nowa i backend uznaje ramki za powtórkę (`duplicate`). Ten endpoint zapomina ostatni `boot_id` i licznik ramek czujnika, więc następna ramka zostanie przyjęta (w wersji 3 dowolna, w wersji 2 BOOT). Odpowiedź `204`, brak czujnika → `404`, inna rola niż admin → `403`. Opis: [boot-id.md](boot-id.md).

---

## 3. Wydania drewna (wyciszanie czujnika)
 
Najważniejsza akcja leśniczego. Bez niej każdy legalny wywóz kończy się alarmem.
 
### `POST /api/v1/sensors/{id}/releases`
 
Leśniczy wydaje drewno przewoźnikowi i potwierdza to w apce. **W apce wybiera czas wyciszenia z przycisków 1 h / 2 h / 4 h**, a apka wylicza z tego `ends_at`.
 
```json
// zapytanie
{ "ends_at": "2026-10-16T14:05:00Z" }
```
 
- `starts_at` nie trzeba podawać, backend wpisze „teraz”,
- bez `ends_at` backend przyjmie domyślne 4 h (`RELEASE_DEFAULT_HOURS`),
- `ends_at` musi być w przyszłości i najwyżej 24 h od teraz (`RELEASE_MAX_HOURS`), inaczej `422`; czas bez strefy = UTC,
- opcjonalnie do ewidencji: `carrier` (przewoźnik, do 100 znaków), `log_count` (liczba kłód, ≥ 0), `comment` (do 500 znaków),
- `created_by` to login z tokena.
```json
// 201
{
  "id": 8,
  "sensor_id": "70B3D57ED0055678",
  "sensor_name": "Skład przy drodze 5",
  "starts_at": "2026-10-16T10:05:00Z",
  "ends_at": "2026-10-16T14:05:00Z",
  "active": true,
  "carrier": null,
  "log_count": null,
  "comment": null,
  "created_by": "blazej"
}
```
 
- `active`: czy wydanie trwa w chwili odpowiedzi
- wydanie dla tego czujnika już trwa → `409` (w `detail` jest jego `id`, żeby apka mogła je zakończyć)
- czujnik niezamontowany (bez lokalizacji) → `409`; dwa równoczesne wydania dla jednego czujnika nie powstaną (blokada wiersza czujnika)
- czujnik z innego leśnictwa albo zapytanie od nadleśniczego → `403`, brak czujnika → `404`

W trakcie wydania `/ingest` zapisuje ramki, ale nie tworzy alarmów, a czujnik ma stan `muted` z `muted_until` = `ends_at`.
 
### `POST /api/v1/releases/{id}/end`
 
Przewoźnik odjechał wcześniej, więc leśniczy kończy wyciszenie od razu i czujnik wraca do czuwania. Odpowiedź `200`: wydanie z `ends_at` ustawionym na „teraz” i `active: false`. Wydanie już zakończone → `409`, brak → `404`, cudze leśnictwo / nadleśniczy → `403`.
 
### `GET /api/v1/releases`
 
Historia wydań: `?sensor_id=...&active=true&from=...&to=...&limit=100&offset=0`. Kształt jak wyżej, lista od najnowszych. Przydaje się w raportach i przy wyjaśnianiu sporów z przewoźnikiem.

- `active=true` tylko trwające, `active=false` tylko zakończone
- `from` / `to`: wydania, które choć częściowo trwały w tym przedziale; czas bez strefy = UTC
- `limit` 1–500 (domyślnie 100)
- leśniczy dostaje wydania swojego leśnictwa, nadleśniczy i admin wszystkie
 
---
 
## 4. Alarmy
 
### `GET /api/v1/alarms`
 
Parametry (wszystkie opcjonalne): `?status=new&sensor_id=70B3D57ED0051234&from=2026-10-01T00:00:00Z&to=2026-10-31T23:59:59Z&limit=100&offset=0`

- `from` / `to` dotyczą chwili wykrycia (`detected_at`); czas bez strefy = UTC
- `limit` 1–500 (domyślnie 100), `offset` do stronicowania
- leśniczy dostaje alarmy swojego leśnictwa, nadleśniczy i admin wszystkie

Sortowane od najnowszego.
 
```json
[
  {
    "id": 41,
    "detected_at": "2026-10-16T09:57:40Z",
    "last_frame_at": "2026-10-16T09:58:40Z",
    "sensor": { "id": "70B3D57ED0051234", "name": "Skład przy drodze 5", "lat": 50.0647, "lon": 19.9450 },
    "event_type": "theft",
    "sources": ["microphone", "vibration"],
    "confidence": 87,
    "duration_s": 40,
    "energy": 180,
    "repeats": 3,
    "possible_tampering": false,
    "status": "new",
    "response": null
  },
  {
    "id": 39,
    "detected_at": "2026-10-15T14:12:03Z",
    "last_frame_at": "2026-10-15T14:13:03Z",
    "sensor": { "id": "70B3D57ED0051234", "name": "Skład przy drodze 5", "lat": 50.0647, "lon": 19.9450 },
    "event_type": "theft",
    "sources": ["vibration"],
    "confidence": 55,
    "duration_s": 12,
    "energy": 60,
    "repeats": 3,
    "possible_tampering": true,
    "status": "false_alarm",
    "response": {
      "by": "blazej",
      "at": "2026-10-15T14:40:00Z",
      "comment": "zwierzę przy stosie",
      "lat": 50.0646,
      "lon": 19.9452
    }
  }
]
```
 
- `sources` pochodzi z ramki: które czujniki zareagowały (`microphone`, `vibration`)
- `possible_tampering: true`, gdy `sources` to same wibracje (bez dźwięku). Apka może wtedy pokazać „możliwa manipulacja przy czujniku”
- `event_type`: kod rodzaju zdarzenia z ramki zamieniony na nazwę. Na razie `1` → `theft`, a każdy inny kod → `unknown`. Listę ustala Kiryl
- `repeats`: z ilu ramek złożył się alarm (urządzenie wysyła ALARM 3 razy, a backend scala ramki z 10 minut w jeden alarm); `last_frame_at` to czas ostatniej z nich
- `confidence`, `duration_s`, `energy`: największe wartości ze scalonych ramek
- alarmy w czasie wydania nie powstają wcale (backend je pomija), więc tej listy nie trzeba filtrować
### `GET /api/v1/alarms/{id}`
 
Jeden alarm, ten sam kształt. Brak alarmu → `404`, alarm z innego leśnictwa → `403`.
 
### `POST /api/v1/alarms/{id}/response`
 
Leśniczy po sprawdzeniu na miejscu. Odpowiedzieć może leśniczy leśnictwa, w którym jest czujnik, oraz admin (np. żeby coś poprawić). Nadleśniczy → `403`.
 
```json
// zapytanie
{ "result": "theft", "comment": "przewoźnik ładował 5 dodatkowych kłód", "lat": 50.0646, "lon": 19.9452 }
```
 
- `result`: `theft` albo `false_alarm`
- `comment` (do 500 znaków), `lat`, `lon` opcjonalne. **Lokalizacji nie sprawdzamy, ufamy leśniczemu.** Apka może jednak dosłać pozycję z telefonu, a serwer tylko ją zapisze jako dowód, że ktoś był na miejscu
- `lat` i `lon` podajemy razem albo wcale; jedna współrzędna albo wartość poza zakresem → `422`
- `response.by` to login z tokena, `response.at` to czas serwera
Odpowiedź `200`: alarm ze zmienionym `status` i uzupełnionym `response`. Ponowna odpowiedź na ten sam alarm zwraca `409`.
 
> Odpowiedź **nie idzie do czujnika** (komunikacja jednostronna), tylko zostaje w bazie: zamyka alarm i jest etykietą dla algorytmu.
 
---
 
## 5. Raporty (nadleśniczy)

Dostęp: `district_manager` i `admin` (wszystkie leśnictwa). Leśniczy dostaje `403`, bez tokena `401`.

Oba endpointy biorą ten sam okres: `from` i `to` są **wymagane**, w formacie `RRRR-MM-DD`. To dni kalendarzowe **czasu polskiego** (`Europe/Warsaw`, z czasem letnim), od `from` 00:00 do końca dnia `to` **włącznie**: alarm z 00:30 1 grudnia należy do 1 grudnia, choć w UTC to jeszcze 30 listopada. Wyjątek od reszty API, gdzie czas jest w UTC, bo okres wybiera nadleśniczy z kalendarza. `to` przed `from`, zła data albo okres dłuższy niż **366 dni** → `422`. Alarm należy do okresu według czasu wykrycia (`detected_at`), wydanie według czasu rozpoczęcia (`starts_at`).

### `GET /api/v1/reports/summary?from=2026-07-01&to=2026-09-30`

```json
{
  "period": { "from": "2026-07-01", "to": "2026-09-30" },
  "alarms": { "total": 23, "theft": 4, "false_alarm": 15, "unanswered": 4 },
  "releases": 31,
  "sensors": { "total": 6, "silent": 1, "low_battery": 2 },
  "per_sensor": [
    { "sensor_id": "70B3D57ED0051234", "name": "Skład przy drodze 5", "alarms": 6, "theft": 2, "false_alarm": 3, "releases": 12 },
    { "sensor_id": "70B3D57ED0055678", "name": "Skład przy szlabanie", "alarms": 2, "theft": 0, "false_alarm": 2, "releases": 9 }
  ],
  "per_week": [
    { "week": "2026-W27", "alarms": 2, "theft": 0 },
    { "week": "2026-W28", "alarms": 3, "theft": 1 }
  ]
}
```

- `alarms.unanswered`: alarmy w statusie `new` (bez odpowiedzi leśniczego); `theft` i `false_alarm` to odpowiedzi leśniczego
- `sensors` to **stan z chwili zapytania**, nie z okresu: `total` to czujniki zamontowane (z lokalizacją), `silent` to te w stanie `silent` ([stan czujnika](#stan-czujnika-state)), `low_battery` to bateria poniżej 20%
- `per_sensor`: zamontowane czujniki oraz te, które miały alarm lub wydanie w okresie; od najwięcej alarmów, potem po nazwie; czujniki bez danych mają zera
- `per_week` służy do wykresu: **każdy** tydzień ISO od `from` do `to` po kolei (`RRRR-Wnn`), także bez alarmów; tydzień zaczyna się w poniedziałek o północy czasu polskiego; tydzień ISO bywa z innego roku niż data (np. 1 stycznia 2027 to `2026-W53`)

### `GET /api/v1/reports/export.csv?from=2026-07-01&to=2026-09-30`

Plik CSV z alarmami **i** wydaniami z okresu w jednej tabeli, od najstarszego (do Excela). Odpowiedź `200`, `Content-Type: text/csv; charset=utf-8`, `Content-Disposition: attachment; filename="raport-2026-07-01_2026-09-30.csv"`, więc frontend robi z tego zwykły link do pobrania (z tokenem w nagłówku trzeba pobrać plik zapytaniem i zapisać go jako plik).

- kodowanie UTF-8 **z BOM**, separator `;`, końce wierszy CRLF: Excel w polskich ustawieniach otwiera plik bez importu i poprawnie pokazuje polskie znaki
- czas **polski** (`Europe/Warsaw`), `RRRR-MM-DD GG:MM:SS`; w nazwach kolumn `(czas polski)`
- pierwszy wiersz to nagłówek; kolumny:

| kolumna | alarm | wydanie |
|---|---|---|
| `typ` | `alarm` | `wydanie` |
| `id`, `czujnik_id`, `czujnik`, `leśnictwo` | tak | tak |
| `start (czas polski)`, `koniec (czas polski)` | wykrycie, ostatnia ramka | początek, koniec wydania |
| `status` | `nowy` / `kradzież` / `fałszywy alarm` | `trwa` / `zakończone` |
| `pewność %`, `źródła`, `powtórzenia` | tak (źródła: `dźwięk, wibracje`) | puste |
| `odpowiedź: kto`, `odpowiedź: kiedy (czas polski)` | tak (puste bez odpowiedzi) | puste |
| `komentarz` | komentarz leśniczego | komentarz do wydania |
| `przewoźnik`, `liczba kłód`, `utworzył` | puste | tak |

- tekst zaczynający się od `=`, `+`, `-` albo `@` dostaje na początku apostrof (`'=…`), żeby Excel nie wykonał go jak formuły; komentarze i nazwy wpisują użytkownicy
- okres bez danych daje plik z samym nagłówkiem

---

## 6. Powiadomienia push (Web Push, VAPID)
 
Standardowy Web Push przeglądarki z kluczami VAPID, bez Firebase. Pushe dostaje tylko leśniczy (`forester`). Nadleśniczy korzysta z raportów.
 
Działa tylko po HTTPS albo na `localhost`. Android (Chrome, Edge, Firefox): w przeglądarce i w zainstalowanej PWA. iPhone (iOS 16.4+): tylko w aplikacji dodanej do ekranu początkowego.
 
### `GET /api/v1/push/vapid-public-key`
 
Klucz publiczny do `pushManager.subscribe({ userVisibleOnly: true, applicationServerKey })`. Front nie wpisuje go na sztywno. Wymaga logowania. Gdy serwer nie ma ustawionego `VAPID_PUBLIC_KEY`: `503` (powiadomienia są wyłączone, reszta aplikacji działa).
 
```json
// 200
{ "public_key": "BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U" }
```
 
Klucz jest w base64url, a `applicationServerKey` przyjmuje go po zamianie na `Uint8Array`.
 
### `POST /api/v1/push/subscriptions`
 
Po zgodzie użytkownika (prośba po kliknięciu przycisku, nie przy wejściu) apka wysyła to, co zwraca `subscription.toJSON()`, plus opcjonalną etykietę urządzenia.
 
```json
// zapytanie
{
  "endpoint": "https://fcm.googleapis.com/fcm/send/dXk0...:APA91b...",
  "expirationTime": null,
  "keys": { "p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM", "auth": "tBHItJI5svbpez7KI4CCXg" },
  "device_label": "Android – Chrome"
}
```
 
- odpowiedź `201` z `{ "id": 5 }`; ten sam `endpoint` wysłany ponownie nadpisuje klucze i właściciela (np. inne konto na tym samym telefonie), duplikatu nie ma, więc można go bezpiecznie wysyłać przy każdym logowaniu,
- `endpoint` musi zaczynać się od `https://`, `keys.p256dh` i `keys.auth` są wymagane (inaczej `422`),
- `expirationTime` backend ignoruje,
- konto inne niż leśniczy → `403`.
 
### `DELETE /api/v1/push/subscriptions?endpoint=…`
 
Przy wylogowaniu, razem z `subscription.unsubscribe()` w przeglądarce. `endpoint` w zapytaniu zakodowany przez `encodeURIComponent`. Odpowiedź `204`, także gdy subskrypcji już nie ma. Usunąć można tylko własną subskrypcję.
 
**Co przychodzi w pushu** (treść wiadomości, w service workerze `event.data.json()`):
 
```json
{
  "type": "alarm",
  "alarm_id": 41,
  "sensor_id": "70B3D57ED0051234",
  "title": "Alarm: Skład przy drodze 5",
  "body": "Możliwe podbieranie drewna, pewność 87%",
  "url": "/alarms/41"
}
```
 
Service worker pokazuje `title` i `body` (`showNotification`), a `notificationclick` otwiera `url`.

Inne typy dotyczą czujnika, nie alarmu. Mają `sensor_id`, nie mają `alarm_id`. `url` dla baterii i braku kontaktu to `/sensors/<id>` (mapa z otwartą pinezką czujnika), a dla końca wydania `/releases/<id>` (panel wydań z tym wydaniem):

```json
{ "type": "low_battery", "sensor_id": "70B3D57ED0051234", "title": "Słaba bateria: Skład przy drodze 5", "body": "Bateria 15%, wymień ją przy najbliższej wizycie", "url": "/sensors/70B3D57ED0051234" }
{ "type": "silent", "sensor_id": "70B3D57ED0051234", "title": "Brak kontaktu: Skład przy drodze 5", "body": "Czujnik nie odzywa się od 13 h", "url": "/sensors/70B3D57ED0051234" }
{ "type": "release_ended", "sensor_id": "70B3D57ED0051234", "release_id": 7, "title": "Koniec wydania: Skład przy drodze 5", "body": "Wyciszenie się skończyło, czujnik znów pilnuje mygły", "url": "/releases/7" }
```
 
**Kiedy backend wysyła.** Push o typie `alarm` leci po **utworzeniu nowego alarmu** (z `/ingest`, po odpowiedzi płytce) do wszystkich subskrypcji aktywnych leśniczych **leśnictwa tego czujnika**. Powtórzenia ramki ALARM, które scalają się z istniejącym alarmem, nie wysyłają kolejnego pusha. Alarm z wyciszonego lub wyłączonego czujnika nie powstaje, więc pusha też nie ma. Nadleśniczy i admin pushy nie dostają.

Pozostałe typy idą do tych samych odbiorców, **raz na zdarzenie**:

| Typ | Kiedy | Kiedy znowu |
|---|---|---|
| `low_battery` | ramka z baterią poniżej `BATTERY_LOW_PCT` (20%) albo heartbeat z flagą słabej baterii (z `/ingest`, po odpowiedzi płytce); nie dla wyłączonego czujnika | gdy bateria wróci do co najmniej progu + 5 pp (wymiana) i znowu spadnie |
| `silent` | czujnik ma stan `silent`: brak ramki dłużej niż `SENSOR_SILENT_AFTER_H`. Nie dla czujnika, który nigdy się nie odezwał (świeżo zamontowany), wyłączonego, z otwartym alarmem ani w trakcie wydania (przyjdzie, gdy ten stan minie) | po kolejnej ramce i kolejnej ciszy |
| `release_ended` | minął `ends_at` wydania. Nie, gdy leśniczy zakończył je sam (`POST /releases/{id}/end`), gdy zaraz zaczęło się następne wydanie, gdy czujnik jest wyłączony, ani gdy skończyło się ponad 1 h temu (np. backend nie działał) | nie |

`silent` i `release_ended` sprawdza pętla w backendzie co `NOTIFY_CHECK_INTERVAL_S` (5 min), więc przychodzą z opóźnieniem do 5 min. Pętla zakłada jeden worker uvicorna (tak jest teraz: `Dockerfile` nie ustawia `--workers`); przy kilku każdy wysyłałby swoje.

Wiadomość ma ważność 1 h (`TTL`): jeśli telefon jest dłużej poza zasięgiem, usługa push ją porzuca.

Gdy usługa push odpowie `404` albo `410` (subskrypcja wygasła, użytkownik cofnął zgodę), backend usuwa subskrypcję. Inne błędy (sieć, `429`, `5xx`) subskrypcji nie usuwają.
 
---
 
## 7. Użytkownicy (admin)
 
### `GET /api/v1/users`
 
```json
[
  { "id": 3, "login": "blazej", "full_name": "Błażej Kowalski", "role": "forester", "range_id": 1, "active": true, "must_change_password": false },
  { "id": 4, "login": "bogdan", "full_name": "Bogdan Nowak", "role": "district_manager", "range_id": null, "active": true, "must_change_password": false }
]
```
 
### `POST /api/v1/users`
 
```json
// zapytanie
{ "login": "nowy.lesniczy", "full_name": "Jan Nowy", "role": "forester", "range_id": 2, "password": "Tymczasowe123!" }
```
 
Odpowiedź `201`: utworzony użytkownik (bez hasła), z `must_change_password: true`, więc przy pierwszym logowaniu musi ustawić własne hasło.

- login zajęty → `409`
- `forester` bez `range_id` albo nieistniejące leśnictwo → `400`
- nieznana rola albo hasło krótsze niż 8 znaków → `422`
 
### `PATCH /api/v1/users/{id}`
 
Zmiana roli, leśnictwa albo dezaktywacja: `{ "active": false }`. Można też zmienić `full_name`. Pola, których nie podasz, zostają bez zmian, a `"range_id": null` odpina leśnictwo. Dezaktywowany użytkownik nie zaloguje się, a jego token od razu przestaje działać.

- `forester` bez leśnictwa albo nieistniejące leśnictwo → `400`
- admin nie może dezaktywować ani zdegradować samego siebie → `409`
- nie ma takiego użytkownika → `404`
 
### `POST /api/v1/users/{id}/reset-password`
 
Admin resetuje hasło, np. gdy leśniczy je zapomniał.
 
```json
// 200
{ "temporary_password": "Xk7-pQ2-mR9" }
```
 
Admin przekazuje hasło tymczasowe leśniczemu, a konto dostaje `must_change_password: true`.
 
### `GET /api/v1/ranges`
 
Lista leśnictw do formularza. Dostępna tylko dla admina.
 
```json
[ { "id": 1, "name": "Leśnictwo Dąbrowa" }, { "id": 2, "name": "Leśnictwo Olszyny" } ]
```

### `GET /api/v1/admin/logs?tail=200`

Ostatnie wpisy logu backendu (aplikacja + uvicorn, bez udanych `/health`), od najstarszego. Tylko admin, w panelu sekcja „Logi”. `tail` 1–2000, domyślnie 200. Bufor jest w pamięci procesu: restart albo wdrożenie go czyści, starsza historia tylko przez `docker compose logs web` na serwerze.

```json
[
  { "time": "2026-11-25T10:25:00.123Z", "level": "ERROR", "logger": "app.routers.ingest", "message": "Zła ramka\nTraceback ..." }
]
```

```bash
curl -s -H "Authorization: Bearer $TOKEN" "https://<adres>/api/v1/admin/logs?tail=500" | jq -r '.[] | "\(.time) \(.level) \(.logger): \(.message)"'
```
 
---
 
## Ustalenia z Agatą (review PR #20)
 
- [x] nazwy ścieżek i pól po angielsku, tak jak w kodzie, opisy po polsku
- [x] długość wyciszenia: w apce przyciski 1 h / 2 h / 4 h, a gdy apka nie poda czasu, backend przyjmuje 4 h
- [x] odświeżanie list co kilkadziesiąt sekund + push, bez WebSocketów
- [x] token ważny 24 h
- [x] pushe tylko dla leśniczego, nadleśniczy ma raporty
- [x] zmiana hasła, reset przez admina, wymuszona zmiana przy pierwszym logowaniu
- [x] lokalizacja przy odpowiedzi na alarm: opcjonalna, tylko zapisywana jako dowód, bez sprawdzania
