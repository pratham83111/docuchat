const REPO_URL = process.env.NEXT_PUBLIC_REPO_URL;

const STEPS = [
  {
    title: "Read and split",
    body: "Each PDF is read page by page and cut into overlapping passages. Every passage remembers the page it came from.",
  },
  {
    title: "Turn passages into vectors",
    body: "A small embedding model (bge-small) converts each passage into numbers that capture its meaning. They are stored in Postgres with pgvector.",
  },
  {
    title: "Search two ways",
    body: "A question is matched by meaning and by exact keywords. The two ranked lists are merged with reciprocal rank fusion, so a passage that scores well on both rises to the top.",
  },
  {
    title: "Answer with citations",
    body: "The best passages go to an open model (gpt-oss-120b on Groq), which has to cite them by number. Each number opens the passage it points to.",
  },
];

export default function About() {
  return (
    <section
      aria-labelledby="how-it-works"
      className="mx-auto w-full max-w-6xl border-t border-rule px-5 pb-20 pt-12"
    >
      <div className="grid gap-x-16 gap-y-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)]">
        <div className="space-y-4">
          <h2 id="how-it-works" className="font-serif text-3xl font-semibold leading-tight text-balance">
            How an answer is found
          </h2>
          <p className="max-w-[44ch] text-ink-soft">
            DocuChat is a retrieval-augmented generation project. It answers only from the documents you
            select, and says so when they do not contain the answer.
          </p>
          <p className="max-w-[44ch] text-sm text-ink-soft">
            Built with Next.js, FastAPI, Postgres with pgvector, fastembed and Groq. This demo accepts text
            PDFs up to 10 MB. Guests can keep 3 documents and ask 20 questions a day; signing in raises
            that to 20 documents and 100 questions a day.
          </p>
          {REPO_URL && (
            <p>
              <a
                href={REPO_URL}
                className="text-sm font-semibold text-signal underline underline-offset-4"
                rel="noopener noreferrer"
                target="_blank"
              >
                View the source on GitHub
              </a>
            </p>
          )}
        </div>
        <ol className="space-y-6">
          {STEPS.map((step, i) => (
            <li key={step.title} className="grid grid-cols-[2rem_minmax(0,1fr)] gap-x-3">
              <span className="font-serif text-xl font-semibold text-ink-soft tabular-nums">{i + 1}</span>
              <div>
                <h3 className="font-semibold">{step.title}</h3>
                <p className="mt-1 max-w-[60ch] font-serif text-[1.0625rem] leading-[1.7]">{step.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
