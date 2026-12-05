import sys
import time

import requests

from app.database import SessionLocal
from app.models import Book

SEARCH_URL = "https://openlibrary.org/search.json"
COVER_URL = "https://covers.openlibrary.org/b/id/{cover_id}-M.jpg"
HEADERS = {"User-Agent": "Biblioteka-Miedzy-Wierszami/1.0 (student project)"}

ORIGINAL_TITLES = {
    "Odkrycie Indii": ("The Discovery of India", "Nehru"),
    "Moje eksperymenty z prawdą": ("The Story of My Experiments with Truth", "Gandhi"),
    "Programowanie obiektowe w C++": ("Object Oriented Programming with C++", "Balagurusamy"),
    "Pozowanie. Przewodnik fotografa": ("The Photographer's Guide to Posing", "Lindsay Adler"),
    "Myśl i bogać się": ("Think and Grow Rich", "Napoleon Hill"),
    "Piąta dyscyplina": ("The Fifth Discipline", "Peter Senge"),
    "Teoria sprawiedliwości": ("A Theory of Justice", "John Rawls"),
    "Jedz, aby żyć": ("Eat to Live", "Joel Fuhrman"),
    "Miasto niebiańskiego ognia": ("City of Heavenly Fire", "Cassandra Clare"),
    "Kod Leonarda da Vinci": ("The Da Vinci Code", "Dan Brown"),
    "Wojna i pokój": ("War and Peace", "Tolstoy"),
    "Automatyzacja nudnych zadań z Pythonem": ("Automate the Boring Stuff with Python", "Al Sweigart"),
    "Skrzydła ognia": ("Wings of Fire", "Abdul Kalam"),
    "Ikigai. Japoński sekret długiego i szczęśliwego życia": ("Ikigai", "Hector Garcia"),
    "Kto będzie płakał, gdy umrzesz?": ("Who Will Cry When You Die", "Robin Sharma"),
    "Bogaty ojciec, biedny ojciec": ("Rich Dad Poor Dad", "Kiyosaki"),
    "Nieśmiertelni z Meluhy": ("The Immortals of Meluha", "Amish Tripathi"),
    "Krótka historia czasu": ("A Brief History of Time", "Stephen Hawking"),
    "Wiem, dlaczego ptak w klatce śpiewa": ("I Know Why the Caged Bird Sings", "Maya Angelou"),
    "Władca much": ("Lord of the Flies", "William Golding"),
    "Oberża na pustkowiu": ("Jamaica Inn", "Daphne du Maurier"),
    "Porwany za młodu": ("Kidnapped", "Robert Louis Stevenson"),
    "Wyspa skarbów": ("Treasure Island", "Robert Louis Stevenson"),
    "Zew krwi": ("The Call of the Wild", "Jack London"),
    "Pajęczyna Charlotty": ("Charlotte's Web", "E. B. White"),
    "O czym szumią wierzby": ("The Wind in the Willows", "Kenneth Grahame"),
    "Bycie i czas": ("Being and Time", "Heidegger"),
    "Państwo": ("The Republic", "Plato"),
    "Krytyka czystego rozumu": ("Critique of Pure Reason", "Kant"),
    "Książę": ("The Prince", "Machiavelli"),
    "Etyka": ("Ethics", "Spinoza"),
    "Długa droga do wolności": ("Long Walk to Freedom", "Nelson Mandela"),
    "Dziennik": ("The Diary of a Young Girl", "Anne Frank"),
    "Autobiografia": ("Autobiography of Mark Twain", "Mark Twain"),
    "Freakonomia": ("Freakonomics", "Levitt"),
    "23 rzeczy, których nie mówią ci o kapitalizmie": ("23 Things They Don't Tell You About Capitalism", "Ha-Joon Chang"),
    "Zwierzęce instynkty": ("Animal Spirits", "Akerlof"),
    "Czarny łabędź": ("The Black Swan", "Taleb"),
    "Rok 1984": ("Nineteen Eighty-Four", "George Orwell"),
    "Władca Pierścieni": ("The Lord of the Rings", "Tolkien"),
    "Chłopiec z latawcem": ("The Kite Runner", "Khaled Hosseini"),
    "Harry Potter i Kamień Filozoficzny": ("Harry Potter and the Philosopher's Stone", "Rowling"),
    "Złodziejka książek": ("The Book Thief", "Markus Zusak"),
    "Historia XX wieku": ("A History of the Twentieth Century", "Martin Gilbert"),
    "Strzelby, zarazki, maszyny": ("Guns, Germs, and Steel", "Jared Diamond"),
    "Świat oświetlony tylko płomieniem": ("A World Lit Only by Fire", "William Manchester"),
    "Krucjaty": ("The Crusades", "Thomas Asbridge"),
    "Poza krawędzią świata": ("Over the Edge of the World", "Laurence Bergreen"),
    "Piękny umysł": ("A Beautiful Mind", "Sylvia Nasar"),
    "Alan Turing. Enigma": ("Alan Turing: The Enigma", "Andrew Hodges"),
    "Churchill": ("Churchill: A Life", "Martin Gilbert"),
    "Opowieść o dwóch miastach": ("A Tale of Two Cities", "Charles Dickens"),
    "Nędznicy": ("Les Misérables", "Victor Hugo"),
    "Pułapki myślenia. O myśleniu szybkim i wolnym": ("Thinking, Fast and Slow", "Kahneman"),
    "Atomowe nawyki": ("Atomic Habits", "James Clear"),
}


def find_cover_id(title: str, author: str) -> int | None:
    response = requests.get(
        SEARCH_URL,
        params={"title": title, "author": author, "limit": 5, "fields": "title,author_name,cover_i"},
        headers=HEADERS,
        timeout=15,
    )
    response.raise_for_status()
    for doc in response.json().get("docs", []):
        if doc.get("cover_i"):
            return doc["cover_i"]
    return None


def main(dry_run: bool) -> None:
    with SessionLocal() as db:
        books = db.query(Book).filter((Book.cover_url.is_(None)) | (Book.cover_url == "")).all()
        print(f"Books without a cover: {len(books)}\n")
        found = 0
        failures_in_a_row = 0
        for book in books:
            title, author = ORIGINAL_TITLES.get(book.title, (book.title, book.author))
            try:
                cover_id = find_cover_id(title, author)
                failures_in_a_row = 0
            except requests.RequestException as e:
                failures_in_a_row += 1
                print(f"  ERROR    {book.title}: {type(e).__name__}")
                if failures_in_a_row >= 3:
                    print("\nOpen Library is unreachable (3 failures in a row). Stopping, nothing saved.")
                    db.rollback()
                    return
                continue
            if cover_id:
                found += 1
                book.cover_url = COVER_URL.format(cover_id=cover_id)
                print(f"  OK       {book.title} -> {book.cover_url}")
            else:
                print(f"  MISSING  {book.title} (searched: {title} / {author})")
            time.sleep(1) 

        if dry_run:
            db.rollback()
            print(f"\nDry run: found {found} covers, nothing saved.")
        else:
            db.commit()
            print(f"\nSaved {found} covers to the database.")

if __name__ == "__main__":
    main(dry_run="--dry-run" in sys.argv)