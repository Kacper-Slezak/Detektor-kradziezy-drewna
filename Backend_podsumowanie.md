# Detektor kradzieży drewna – backend (dokumentacja techniczna)

**Autor części:** Kacper Ślęzak (backend, CI/CD, wdrożenie) · **Repozytorium:** [github.com/Kacper-Slezak/Detektor-kradziezy-drewna](https://github.com/Kacper-Slezak/Detektor-kradziezy-drewna) · **Kod:** katalog [backend/](backend/README.md)

## 1. Rola backendu w systemie

Czujnik (LoPy) przy stosie drewna wykrywa silnik i drgania, po czym wysyła krótką ramkę binarną przez Wi-Fi (droga LoRa/TTN jest przygotowana, ale odłożona, patrz sekcja 3). Backend odbiera ramki, zapisuje je w bazie szeregów czasowych, tworzy alarmy i wysyła powiadomienie push do aplikacji PWA leśniczego. Legalny wywóz nie daje alarmu, bo leśniczy otwiera wcześniej „wydanie”, które wycisza czujnik. Stos: Python 3.13, FastAPI, SQLAlchemy (async), PostgreSQL + TimescaleDB, Alembic, Docker Compose, GitHub Actions, Caddy.

## 2. Implementacja od zera – kolejne kroki

Kroki w kolejności, w jakiej powstawał backend. Każdy podaje reguły potrzebne do napisania go ponownie i miejsce w kodzie, w którym są zaimplementowane.

- **Szkielet.** FastAPI z prefiksem `/api/v1`, SQLAlchemy w trybie async (asyncpg), konfiguracja ze zmiennych środowiskowych (pydantic-settings), PostgreSQL z TimescaleDB w Docker Compose: [main.py](backend/app/main.py), [config.py](backend/app/config.py), [db.py](backend/app/db.py), [docker-compose.yml](backend/docker-compose.yml). Przed kodem spisany kontrakt API dla frontendu: [api.md](docs/backend/api.md).
- **Dekoder ramek** ([decoder.py](backend/app/protocol/decoder.py), `decode`; specyfikacja [protocol.md](docs/protocol.md)). Wszystkie liczby big-endian. Bajt 0: wersja (4 górne bity) i typ (4 dolne), potem licznik `uint16`; w wersji 3 przed licznikiem `boot_id` `uint16`. Treść ALARM (7 B): rodzaj, źródła (bit 0 mikrofon, bit 1 drgania), pewność 0–100, czas trwania `uint16` [s], energia, bateria %. HEARTBEAT (3 B): bateria, liczba odrzuconych zdarzeń, flagi. BOOT (3 B): wersja firmware, przyczyna restartu, bateria. Do testów i symulatora potrzebny jest też enkoder ([encoder.py](backend/app/protocol/encoder.py)); wyrocznią testów są przykłady z protocol.md.
- **Model danych** ([models.py](backend/app/models.py), migracje Alembic w [alembic/versions/](backend/alembic/versions/6fcd82393702_pelny_model_danych.py)). Tabele: `ranges` (leśnictwa), `users`, `sensors` (klucz: DevEUI; ostatni licznik, `last_boot_id`, `last_seen`, bateria), `messages` (surowa i zdekodowana ramka), `alarms` (status `new` / `theft` / `false_alarm`, odpowiedź leśniczego), `releases`, `push_subscriptions`. `messages` to hypertable po `received_at` z kluczem `(id, received_at)` i retencją 90 dni.
- **Odbiór ramki** `POST /ingest` ([routers/ingest.py](backend/app/routers/ingest.py), [services/ingest.py](backend/app/services/ingest.py), funkcja `ingest`). Kolejność: klucz `X-Ingest-Key` (`secrets.compare_digest`, inaczej 401) → odszyfrowanie AES-128 (`decrypt_payload_hex`; blok 16 B, dopełnienie zerami obcinane według `frame_length`) → dekodowanie (błąd: 422) → czujnik (nieznany: 404) → ochrona przed powtórką → zapis wiadomości, baterii i `last_seen` → alarm. Powtórka: ramka jest nowa, gdy `d = (nowy − ostatni) mod 65536` spełnia `0 < d ≤ 32768` (`_older_or_equal`, poprawne przy przekręceniu licznika); w wersji 3 porównywana jest para `(boot_id, licznik)` (`is_replay`). Alarm nie powstaje, gdy czujnik jest wyłączony albo trwa wydanie `starts_at ≤ t < ends_at` (`_is_muted`). Firmware wysyła ALARM 3 razy, więc ramki z okna 600 s łączą się w jeden alarm z maksimum pewności i czasu (`_handle_alarm`).
- **Logowanie i role** ([security.py](backend/app/security.py), [deps.py](backend/app/deps.py), [scope.py](backend/app/scope.py)). Hasła argon2, token JWT HS256 ważny 24 h. Konto z hasłem tymczasowym (`must_change_password`) ma dostęp tylko do `/auth/me` i `/auth/change-password`. `require_role` sprawdza rolę (leśniczy, nadleśniczy, admin), a `range_filter` zawęża zapytania do leśnictwa leśniczego.
- **Stan czujnika** liczony przy odczycie, nie zapisywany (`compute_state` w [services/sensors.py](backend/app/services/sensors.py)). Pierwsza pasująca reguła: archiwalny → nieaktywny (wyłączony albo bez GPS) → alarm (bez odpowiedzi) → wyciszony (trwa wydanie) → milczy (brak ramki > 12 h) → ok.
- **Archiwizacja czujnika** (`POST /sensors/{id}/archive` w [routers/sensors.py](backend/app/routers/sensors.py), tylko admin, z powodem). Trwałe wycofanie bez powrotu, w odróżnieniu od chwilowego wyłączenia (`active=false`) i od usuwania, które jest dozwolone tylko dla czujnika bez historii. Ustawia `archived_at`, `archived_by`, `archive_reason`; czujnik znika z mapy, list i liczników w raportach, ale jego alarmy i wydania zostają w historii. `/ingest` odrzuca jego ramki kodem 410 (`ArchivedSensorError`), a edycja, montaż i wydanie dają 409.
- **Wydania i montaż** ([routers/releases.py](backend/app/routers/releases.py), [routers/sensors.py](backend/app/routers/sensors.py)). Wydanie domyślnie 4 h, najwyżej 24 h, drugie trwające na tym samym czujniku → 409. Montaż zapisuje nazwę i GPS z telefonu.
- **Powiadomienia Web Push** ([services/push.py](backend/app/services/push.py)). Klucze VAPID, subskrypcje z przeglądarki. Alarm wysyłany przez `BackgroundTasks` po odpowiedzi na `/ingest`; czujnik milczący i koniec wydania sprawdza co 300 s pętla `run_periodic_checks` uruchamiana w `lifespan`. Subskrypcja, dla której usługa push zwraca 404/410, jest usuwana.
- **Raporty, logi, dane demo.** Podsumowanie okresu (tygodnie ISO) i CSV: [services/reports.py](backend/app/services/reports.py); logi dla admina: [routers/admin.py](backend/app/routers/admin.py); historia demo w [demo.py](backend/app/demo.py) przechodzi przez tę samą funkcję `ingest` co prawdziwe ramki; [tools/simulator.py](backend/tools/simulator.py) pakuje ramki enkoderem jak firmware.
- **CI/CD i wdrożenie.** [ci.yml](.github/workflows/ci.yml): ruff, pytest na SQLite w pamięci, migracje w obie strony na prawdziwym TimescaleDB; [obrazy.yml](.github/workflows/obrazy.yml): obrazy do GHCR. Serwer (1 GB RAM): Caddy jako jedyne wejście (`/api` do backendu, reszta to PWA), limity pamięci kontenerów, [auto-update.sh](deploy/auto-update.sh), [backup.sh](deploy/backup.sh); opis w [wdrozenie.md](docs/wdrozenie.md).

Uruchomienie gotowego kodu i test całego systemu: [backend/README.md](backend/README.md), [docs/testowanie.md](docs/testowanie.md).

## 3. Rozwiązania rozważane, a niewdrożone

- **Firebase Cloud Messaging** zamiast Web Push – pierwszy model danych zakładał tokeny FCM; po uzgodnieniu z frontendem wybrano standard Web Push z VAPID: bez konta Google i bez SDK w PWA.
- **`create_all` zamiast migracji** – użyte na początku, zastąpione Alembic, bo hypertable, retencja i zmiany schematu na działającym serwerze wymagają wersjonowanych migracji.
- **Stan czujnika zapisany w bazie** – odrzucone na rzecz wyliczania przy odczycie, żeby stan nie rozjeżdżał się z ramkami i wydaniami.
- **FCnt z LoRaWAN jako licznik** – odrzucony, bo droga Wi-Fi go nie ma; zamiast tego licznik 2 B w ramce i `boot_id` w pamięci nieulotnej płytki. Z tego samego powodu dodano AES-128 we własnym zakresie.
- **LoRaWAN przez TTN – przygotowane i odłożone.** Ramki zaprojektowano pod budżet radiowy TTN (ok. 30 s nadawania na dobę, przy SF12 ok. 25 ramek), dobrano antenę 868 MHz ([comms/](comms/README.md)), a format wejścia `/ingest` jest wspólny dla bramki i TTN. Projekt działa jednak przez Wi-Fi, a adapter webhooka TTN (`/ingest/ttn`) nie powstał.
- **Odłożone:** uwierzytelnienie ramek (MIC: AES-CMAC / AES-CCM) w miejsce samego szyfrowania ECB oraz korelacja alarmów z wielu czujników (wichura vs kradzież).

## 4. Wkład autora i współpraca

Backend zaprojektowałem i w większości napisałem, od pustego repozytorium do wdrożenia: ok. 25 pull requestów, 28 endpointów w 9 modułach. Martyna dołożyła do backendu odszyfrowanie ramek AES-128 i ramkę wersji 3 (`boot_id` w nagłówku każdej ramki). Moje były: `boot_id` w ramce BOOT (wersja 2) i szyfrowanie ramek w symulatorze. Przygotowałem też szkielet repozytorium, szablon PR, CI i dokumentację backendu. Interfejsy uzgadniałem z zespołem: kontrakt API i Web Push z frontendem (Agata), format ramek z firmware (Damian, Martyna) i sprzętem (Wojtek), pola wyniku detekcji z Kirylem.

**Code review.** Przeglądałem pull requesty pozostałych osób: 25 PR, w tym 16 PR frontendu Agaty (szkielet aplikacji, logowanie, panel admina, mapa, alarmy, wydania, montaż, push, PWA), a także PR-y firmware, sprzętu (schemat KiCad), komunikacji i szyfrowania. Review sprawdzało przede wszystkim zgodność z kontraktem API i protokołem ramek.

**Poza backendem.** Pod koniec projektu współpracowałem z Kirylem nad udoskonaleniem jego algorytmu detekcji silnika: dodałem nowe cechy sygnału, trenowałem modele i powiększyłem zbiór nagrań do uczenia. Wynik to detektor v2 dla LoPy ([engine_v2/](detection/micropython/engine_v2/README.md), firmware [deploy/v2/main.py](detection/micropython/deploy/v2/main.py)), wprowadzony w PR współtworzonym z Kirylem.

## 5. Źródła

- Setting up a FastAPI App with Async SQLAlchemy 2.0 & Pydantic V2 (Medium): <https://medium.com/@tclaitken/setting-up-a-fastapi-app-with-async-sqlalchemy-2-0-pydantic-v2-e6c540be4308>
- FastAPI with Async SQLAlchemy, SQLModel, and Alembic (TestDriven.io): <https://testdriven.io/blog/fastapi-sqlmodel/>
- FastAPI – OAuth2 with Password (and hashing), Bearer with JWT tokens: <https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/>
- How to Use TimescaleDB with Python (OneUptime): <https://oneuptime.com/blog/post/2026-02-02-timescaledb-python/view>
- Sending VAPID identified WebPush Notifications via Mozilla's Push Service (Mozilla): <https://blog.mozilla.org/services/2016/08/23/sending-VAPID-identified-WebPush-notifications-via-mozillas-push-service/>
- pywebpush – README z przykładami: <https://github.com/web-push-libs/pywebpush>
- Deploying a Containerized Backend to a VPS with Docker Compose & GitHub Actions (DEV): <https://dev.to/saint_vandora/deploying-a-containerized-backend-to-a-vps-with-docker-compose-github-actions-a-beginners-39m5>
- How to Host Docker Apps on Ubuntu with Caddy and Docker Compose (DEV): <https://dev.to/hostnextra/how-to-host-docker-apps-on-ubuntu-2604-with-caddy-and-docker-compose-ige>
- How do I take a neural network in Python and run it on a microcontroller? (DEV): <https://dev.to/carolineee/how-do-i-take-a-neural-network-in-python-and-run-it-on-a-microcontroller-5hlb>
