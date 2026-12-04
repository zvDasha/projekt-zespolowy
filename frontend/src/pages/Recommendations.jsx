import { Link } from 'react-router-dom';
import { Sparkles } from 'lucide-react';
import BookCard from '../components/BookCard';
import { ErrorBox, Loading, Notice, PageTitle } from '../components/UI';
import { useApi } from '../hooks';

export default function Recommendations() {
  // useApi refreshes automatically on WebSocket "library:update" and on window focus
  const { data, loading, error, reload } = useApi('/recommendations?limit=12');
  const signals = data?.used_signals || [];

  return (
    <>
      <PageTitle eyebrow="COŚ SPECJALNIE DLA CIEBIE" title="Rekomendacje AI">
        Książki dobrane na podstawie kierunku studiów, zainteresowań i Twoich opinii.
      </PageTitle>
      <ErrorBox error={error} reload={reload} />
      {loading && !data ? (
        <Loading />
      ) : (
        data && (
          <>
            {!signals.includes('text_similarity') ? (
              <Notice>
                Na razie polecamy najlepiej oceniane książki.{' '}
                <Link to="/profil">Uzupełnij kierunek studiów i zainteresowania</Link>, aby dostać
                propozycje dopasowane do Ciebie.
              </Notice>
            ) : (
              !signals.includes('reviews') && (
                <Notice>Oceniaj przeczytane książki — każda opinia sprawia, że rekomendacje są trafniejsze.</Notice>
              )
            )}
            {data.items.length ? (
              <div className="book-grid recommendation-grid">
                {data.items.map((book) => (
                  <div className="recommendation" key={book.id}>
                    <BookCard book={book} />
                    <ul className="reasons" aria-label={`Dlaczego polecamy: ${book.title}`}>
                      {book.reasons.map((reason) => (
                        <li key={reason}>
                          <Sparkles size={13} aria-hidden="true" />
                          {reason}
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty-state">
                <Sparkles size={36} strokeWidth={1.3} />
                <h2>Na razie nie mamy nic nowego</h2>
                <p>Wszystkie książki z katalogu masz już za sobą. Zajrzyj tu, gdy pojawią się nowości.</p>
                <Link className="button button-outline" to="/katalog">
                  Przeglądaj katalog
                </Link>
              </div>
            )}
          </>
        )
      )}
    </>
  );
}