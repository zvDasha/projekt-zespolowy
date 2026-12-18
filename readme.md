# Uruchomienie projektu

Aplikacja korzysta z React, FastAPI i PostgreSQL. Wymagany jest działający Docker Compose. Polecenia Bash są wykonywane z głównego katalogu projektu.

## 1. Uruchomienie przez Docker

Jeżeli brakuje pliku `.env`, należy utworzyć go z szablonu:

```bash
cp .env.example .env
```

Uruchom aplikację i poczekaj na zakończenie budowania:

```bash
docker compose up -d --build
```

Strona jest dostępna pod adresem [localhost:3000](http://localhost:3000), backend na porcie `8000`, a dokumentacja API w [Swagger UI](http://localhost:8000/docs). Baza danych korzysta z portu `5432`.

Nowa baza automatycznie otrzymuje przykładowe książki (wraz z okładkami) i konta:

| Rola | E-mail | Hasło |
| --- | --- | --- |
| Czytelnik | maja@library.pl | maja123 |
| Bibliotekarz | librarian@library.pl | lib123 |
| Administrator | admin@library.pl | admin123 |
| Superadministrator | superadmin@library.pl | superadmin123 |

## 2. Dodawanie książek i okładek

Zaloguj się jako bibliotekarz lub administrator.
W panelu zarządzania dodaj książki ręcznie albo otwórz **Import książek**.
Wybierz CSV/XLSX, sprawdź plik i kliknij **Importuj poprawne wiersze**.

Po imporcie uruchom wyszukiwanie okładek w kontenerze:

```bash
docker compose exec backend python -u -m scripts.fetch_covers
```

Poczekaj na **`Saved N covers to the database.`** — dopiero wtedy zapis jest zakończony.
Odśwież stronę przez **Ctrl+Shift+R**.

## 3. Zatrzymanie i ponowny start

```bash
docker compose down
docker compose up -d
```

Nie dodawaj `-v` do `down`, jeśli chcesz zachować dane.
Po zmianach w kodzie lub zależnościach uruchom `docker compose up -d --build`.

## 4. Gdy coś nie działa

Sprawdź kontenery i logi backendu:

```bash
docker compose ps
docker compose logs --tail=50 backend
```
