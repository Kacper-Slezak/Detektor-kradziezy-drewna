# Detektor kradzieży drewna – frontend (dokumentacja techniczna)

**Autorka części:** Agata Ślusarczyk (frontend, aplikacja PWA) · **Repozytorium:** [github.com/Kacper-Slezak/Detektor-kradziezy-drewna](https://github.com/Kacper-Slezak/Detektor-kradziezy-drewna) · **Kod:** katalog [frontend/](frontend/), opisy w [docs/frontend/](docs/frontend/README.md)

## 1. Rola frontendu w systemie

Frontend to aplikacja, z której korzystają wymienione osoby: leśniczy w terenie na telefonie z Androidem, nadleśniczy i administrator w biurze na komputerze. Jedna aplikacja PWA (instalowana z przeglądarki) pokazuje inny widok każdej roli. Leśniczy montuje czujniki przy stosach drewna, odbiera powiadomienia o alarmach, odpowiada na nie i otwiera wydania, które wyciszają czujnik na czas legalnego wywozu. Nadleśniczy widzi mapę wszystkich czujników i raporty. Administrator zakłada konta i rejestruje czujniki. Wszystkie dane idą przez REST API backendu. Technologie: React 19 + TypeScript, Vite, Tailwind CSS 4 i shadcn/ui, Leaflet z mapą OpenStreetMap, i18next (PL/EN), vite-plugin-pwa, Vitest + Testing Library, oxlint, Docker.

![Mapa czujników leśniczego](docs/frontend/img/mapa.png)
*Rys. 1. Mapa czujników leśniczego: pinezki w kolorach stanu, legenda, dymek czujnika.*

## 2. Implementacja od zera – kolejne kroki

Kroki w kolejności, w jakiej powstawał frontend. Każdy podaje reguły potrzebne do napisania go ponownie i miejsce w kodzie; pełny opis każdej funkcji (z testem ręcznym) jest w [docs/frontend/](docs/frontend/README.md).

- **Koncepcja i persony** ([koncepcja.md](docs/frontend/koncepcja.md), [persony](docs/persony/README.md)). Przed kodem: persony leśniczego, nadleśniczego i administratora oraz anty-persona (nieuczciwy przewoźnik) ze scenariuszami, widoki dla każdej roli, porównanie bibliotek UI i lista endpointów potrzebnych od backendu, z której Kacper spisał kontrakt [api.md](docs/backend/api.md).
- **Szkielet** ([vite.config.ts](frontend/vite.config.ts), [docker.md](docs/frontend/docker.md)). Vite + React + TypeScript, alias `@` na `src/`, Tailwind 4 przez wtyczkę Vite, komponenty shadcn/ui kopiowane do [components/ui/](frontend/src/components/ui/). Serwer deweloperski przekazuje `/api` do FastAPI (`API_TARGET`, domyślnie `localhost:8000`), więc frontend i API są pod jednym adresem, bez CORS. **Tryb mock** (`VITE_USE_MOCK=true`): każda funkcja w [api/](frontend/src/api/) zamiast `fetch` wywołuje odpowiednik z [mock.ts](frontend/src/api/mock.ts), który trzyma dane w pamięci i odtwarza reguły backendu (role, kody 403/409/422). Dzięki temu frontend powstawał równolegle z backendem.
- **Komunikacja z API i logowanie** ([client.ts](frontend/src/api/client.ts), [auth.ts](frontend/src/api/auth.ts), [App.tsx](frontend/src/App.tsx)). `apiFetch` dokleja `/api/v1`, token JWT z `localStorage` w nagłówku `Authorization: Bearer`, a każdą odpowiedź poza 2xx zamienia na `ApiError` z kodem i komunikatem backendu. Po starcie `me()` sprawdza token; `401` wylogowuje. Konto z `must_change_password` widzi tylko [ChangePasswordPage](frontend/src/pages/ChangePasswordPage.tsx). Widok zależy od roli: admin dostaje panel ([AdminLayout.tsx](frontend/src/components/AdminLayout.tsx)), pozostali mapę z menu ([MapPage.tsx](frontend/src/pages/MapPage.tsx)).
- **Adresy widoków** ([route.ts](frontend/src/lib/route.ts)). Bez biblioteki routera: `parseRoute` zamienia ścieżkę na widok (`/alarms/<id>`, `/releases/<id>`, `/sensors/<id>`, reszta to mapa), a `goTo` dodaje wpis `history.pushState`, więc działa przycisk „wstecz” w telefonie. Z tych adresów korzystają powiadomienia push.
- **PWA** ([vite.config.ts](frontend/vite.config.ts), [pwa.md](docs/frontend/pwa.md)). `vite-plugin-pwa` generuje manifest (`display: standalone`, ikony 192/512 i maskable) i service worker Workbox, który trzyma w telefonie pliki aplikacji, ale nigdy odpowiedzi `/api`. `registerType: autoUpdate` i [pwa-update.ts](frontend/src/lib/pwa-update.ts) podmieniają wersję po wdrożeniu; [install-prompt.ts](frontend/src/lib/install-prompt.ts) obsługuje przycisk **Zainstaluj**. Service worker działa tylko na https albo `localhost`
- **Panel admina** ([panel-admina.md](docs/frontend/panel-admina.md), [UsersPage](frontend/src/pages/UsersPage.tsx), [SensorsPage](frontend/src/pages/SensorsPage.tsx), [LogsPage](frontend/src/pages/LogsPage.tsx)). Konta: login proponowany z imienia i nazwiska (`loginFromName`), hasło tymczasowe z `crypto.getRandomValues` (`generateTempPassword`), edycja, dezaktywacja, reset hasła. Czujniki: rejestracja po DevEUI ([sensor-id.ts](frontend/src/lib/sensor-id.ts)), edycja, wyłączenie, usunięcie (tylko bez historii), archiwizacja. Logi backendu. Motyw jasny/ciemny/systemowy ([theme.ts](frontend/src/lib/theme.ts)) i język PL/EN.
- **Mapa czujników** ([SensorMap.tsx](frontend/src/components/SensorMap.tsx), [mapa.md](docs/frontend/mapa.md)). `react-leaflet` z kafelkami OpenStreetMap ([map-tiles.ts](frontend/src/lib/map-tiles.ts)). Stan pinezki liczy backend (`ok`, `alarm`, `muted`, `silent`, `inactive`); kolory są w `STATUS_DOT` ([sensor-status.ts](frontend/src/lib/sensor-status.ts)), a bateria poniżej 20% jest oznaczona. Mapa na starcie obejmuje wszystkie pinezki (`latLngBounds`), a lista odświeża się co 20 s (`REFRESH_MS`).
- **Alarmy** ([AlarmsPage.tsx](frontend/src/pages/AlarmsPage.tsx), [AlarmAnswerForm.tsx](frontend/src/components/AlarmAnswerForm.tsx), [alarmy.md](docs/frontend/alarmy.md)). Lista z filtrem statusu; leśniczy odpowiada „kradzież” albo „fałszywy alarm” z komentarzem (`POST /alarms/{id}/response`, `respondToAlarm` w [alarms.ts](frontend/src/api/alarms.ts)); druga odpowiedź na ten sam alarm to 409.
- **Montaż czujnika** ([MountSensorForm.tsx](frontend/src/components/MountSensorForm.tsx), [montaz.md](docs/frontend/montaz.md)). Pozycja z `getPosition` ([geolocation.ts](frontend/src/lib/geolocation.ts)): `enableHighAccuracy`, `maximumAge: 0`, limit 20 s, błędy jako kody (`denied`, `timeout`, `insecure`…) z tekstem w tłumaczeniach; dokładność gorsza niż 50 m daje ostrzeżenie. Gdy GPS zawodzi: [PickLocationMap.tsx](frontend/src/components/PickLocationMap.tsx), mała mapa z krzyżykiem pośrodku, **Tu** oddaje środek mapy, dopiero od przybliżenia 15; albo wpisane współrzędne (`parseCoords` w [coords.ts](frontend/src/lib/coords.ts): stopnie dziesiętne, kropka lub przecinek, N/S/E/W, tylko obszar Polski). Przeniesienie czujnika to ten sam formularz z `moving`.
- **Wydania drewna** ([ReleaseForm.tsx](frontend/src/components/ReleaseForm.tsx), [ReleasesPage.tsx](frontend/src/pages/ReleasesPage.tsx), [wydania.md](docs/frontend/wydania.md)). Wyciszenie czujnika na czas wywozu: przewoźnik, liczba kłód, czas do wyboru 1, 2 albo 4 h (backend przyjmuje najwyżej 24 h), kończenie wcześniej z potwierdzeniem, historia z filtrami.
- **Powiadomienia Web Push** ([push.ts](frontend/src/lib/push.ts), [sw-push.js](frontend/public/sw-push.js), [push.md](docs/frontend/push.md)). `enablePush` (wywołane kliknięciem, bo inaczej przeglądarka odrzuca prośbę): `Notification.requestPermission` → klucz z `GET /push/vapid-public-key` → `pushManager.subscribe({ userVisibleOnly, applicationServerKey })` → `POST /push/subscriptions` z nazwą urządzenia. Subskrypcja z innym kluczem serwera jest odnawiana. Service worker na zdarzenie `push` pokazuje powiadomienie, a na `notificationclick` otwiera adres z danych (tylko ścieżki zaczynające się od `/`). `disablePush` przy wylogowaniu usuwa subskrypcję, żeby następna osoba na telefonie nie dostawała cudzych alarmów.
- **Praca bez internetu** ([offline.ts](frontend/src/lib/offline.ts), [outbox.ts](frontend/src/lib/outbox.ts), [offline.md](docs/frontend/offline.md)). Brak internetu to `TypeError` z `fetch` albo 502/503/504 z serwera pośredniczącego (`isOffline`). Użytkownik i ostatnia lista czujników leżą w `localStorage` z loginem właściciela i godziną; bez sieci mapa pokazuje je z paskiem „Dane z …”. Montaż bez sieci trafia do kolejki (`queueMount`, jeden wpis na czujnik), `withQueued` nakłada go na mapę, a `sendQueued` wysyła przy starcie, zdarzeniu `online` i co 20 s. Odmowę serwera (np. 403) leśniczy ponawia albo odrzuca; wylogowanie czyści dane.
- **Raporty** ([ReportsPage.tsx](frontend/src/pages/ReportsPage.tsx), [report-period.ts](frontend/src/lib/report-period.ts), [raporty.md](docs/frontend/raporty.md)). Okres sprawdzany przed zapytaniem jak w backendzie (kolejność dat, najwyżej 366 dni); kafelki, wykres alarmów w tygodniach ISO ze słupków CSS z tabelą dla czytników ekranu, tabela czujników. CSV pobiera `apiDownload` z tokenem, bo zwykły link nie wyśle nagłówka `Authorization`.
- **Jakość i dostępność.** Testy Vitest + Testing Library dla każdej funkcji (ponad 330; strony testowane tak, jak używa ich człowiek: po rolach i etykietach), `tsc` i oxlint. Teksty tylko w [pl.json](frontend/src/locales/pl.json)/[en.json](frontend/src/locales/en.json); [i18next.d.ts](frontend/src/i18next.d.ts) typuje klucze, więc literówka w kluczu nie przejdzie kompilacji. Przyciski formularzy używanych w terenie mają 48 px wysokości (`h-12`), żeby trafić w nie kciukiem.

![Montaż czujnika na telefonie](docs/frontend/img/montaz.png)
*Rys. 2. Montaż czujnika: pozycja z GPS albo wskazana na mapie.*

![Raporty nadleśniczego](docs/frontend/img/raporty.png)
*Rys. 3. Raporty nadleśniczego: kafelki, alarmy w tygodniach, tabela czujników.*

Uruchomienie: [frontend/README.md](frontend/README.md) i [docs/testowanie.md](docs/testowanie.md); bez backendu: `VITE_USE_MOCK=true npm run dev`.

## 3. Rozwiązania rozważane, a niewdrożone

- **Aplikacja natywna na Androida** – odrzucona na rzecz PWA: jeden kod dla telefonu i komputera, instalacja bez sklepu, aktualizacja po wdrożeniu bez udziału użytkownika.
- **Mantine, MUI, sam Tailwind** – porównane w [koncepcji](docs/frontend/koncepcja.md). Wybrane shadcn/ui: gotowe, dostępne komponenty (Radix), których kod jest w projekcie i da się go zmieniać, a styl to zwykły Tailwind.
- **Firebase Cloud Messaging** – odrzucone razem z backendem na rzecz standardu Web Push z VAPID: bez konta Google i bez SDK w PWA.
- **Sam GPS przy montażu** – w gęstym lesie pozycja bywała słaba lub nie przychodziła wcale, więc doszło wskazanie miejsca na mapie i wpisanie współrzędnych.

## 4. Wkład autorki i współpraca

Frontend zaprojektowałam i napisałam od koncepcji i person do działającej aplikacji: ok. 25 pull requestów, widoki dla trzech ról, opis każdej funkcji w [docs/frontend/](docs/frontend/README.md). Kontrakt API i powiadomienia Web Push uzgadniałam z Kacprem (backend), który przeglądał moje pull requesty pod kątem zgodności z API. Wdrożenie aplikacji na serwer (Caddy serwuje PWA, a `/api` kieruje do backendu) przygotował Kacper.

## 5. Źródła

- React – dokumentacja: <https://react.dev/learn>
- Vite PWA – dokumentacja: <https://vite-pwa-org.netlify.app/guide/>
- shadcn/ui – dokumentacja: <https://ui.shadcn.com/docs>
- React Leaflet – dokumentacja: <https://react-leaflet.js.org/docs/start-introduction/>
- Push API i Notifications API (MDN): <https://developer.mozilla.org/en-US/docs/Web/API/Push_API>
- Geolocation API (MDN): <https://developer.mozilla.org/en-US/docs/Web/API/Geolocation_API>
- Testing Library – zasady testowania: <https://testing-library.com/docs/guiding-principles>
