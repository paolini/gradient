import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { Course, Exercise, ExerciseKind, ExerciseRevision, ExerciseSummary, ExerciseVariant, MutationResult, TypstIssue, TypstPreview } from './api';
import Dialog from './Dialog';
import { LOADING, useBreadcrumbs, useLeaveGuard } from './breadcrumbs';
import { LoadError, NotFound, PageDetails, courseDetails, courseHref, courseLabel, examHref, formatDateTime, message, Required, RequiredLegend, useList } from './common';

const LETTERS = 'ABCDEFGHIJ';
const MAX_OPTIONS = 10;
// Dopo la creazione l'editor viene ricreato con il nuovo indirizzo: la conferma passa da qui.
let justCreated: string | null = null;

/** Elenco degli esercizi di un corso oppure, senza corso, dell'archivio personale. */
export const exercisesHref = (courseId?: string | null) => courseId ? `${courseHref(courseId)}/esercizi` : '#/esercizi';
export const exerciseHref = (id: string, courseId?: string | null) => `${exercisesHref(courseId)}/${encodeURIComponent(id)}`;
export const KIND_NAMES: Record<ExerciseKind, string> = { CHOICE: 'Risposta multipla', OPEN: 'Risposta aperta' };
export const pointsText = (points: string) => points === '1' ? '1 punto' : `${points} punti`;

export function ExercisesPage({ courseId = null }: { courseId?: string | null }) {
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [kind, setKind] = useState<ExerciseKind | ''>('');
  const [state, setState] = useState<{ items: ExerciseSummary[]; loading: boolean; error: string }>({ items: [], loading: true, error: '' });
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 250);
    return () => clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    let active = true;
    setState(current => ({ ...current, loading: true, error: '' }));
    graphql<{ exercises: ExerciseSummary[] }>(operations.exercises, { search: query || null, kind: kind || null, courseId }).then(
      data => { if (active) setState({ items: data.exercises, loading: false, error: '' }); },
      failure => { if (active) setState({ items: [], loading: false, error: message(failure, 'Caricamento non riuscito.') }); },
    );
    return () => { active = false; };
  }, [query, kind, revision, courseId]);
  const filtered = Boolean(query || kind);
  const courses = useList<Course>(operations.courses, 'courses', null, 0);
  const course = courseId ? courses.items.find(item => item.id === courseId) : undefined;
  useBreadcrumbs(courseId ? [{ label: course ? courseLabel(course) : LOADING, href: courseHref(courseId) }, { label: 'Esercizi del corso' }] : [{ label: 'Esercizi personali' }]);
  if (courseId && !courses.loading && !courses.error && !course) return <NotFound text="Corso non trovato." />;
  const base = exercisesHref(courseId);

  return <>
    <div className="page-heading"><div>{courseId
      ? <p>{course ? `${course.name} · ${courseDetails(course)}. ` : ''}Proposte di esercizi da cui scegliere per i compiti del corso, accessibili a chi vi insegna.</p>
      : <p>Archivio personale degli esercizi a risposta multipla e a risposta aperta, utilizzabile in tutti i tuoi corsi.</p>}</div>
      <div className="actions"><a className="button secondary" href={`${base}/nuovo-aperto`}>+ Risposta aperta</a>
        <a className="button" href={`${base}/nuovo`}>+ Risposta multipla</a></div></div>
    <div className="search-row">
      <label className="search">Cerca<input type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Titolo, testo, risposte o soluzione" /></label>
      <label>Tipo<select value={kind} onChange={event => setKind(event.target.value as ExerciseKind | '')}>
        <option value="">Tutti</option><option value="CHOICE">{KIND_NAMES.CHOICE}</option><option value="OPEN">{KIND_NAMES.OPEN}</option>
      </select></label>
    </div>
    {state.error && <LoadError text={state.error} onRetry={() => setRevision(value => value + 1)} />}
    {state.loading && !state.items.length ? <p role="status">Caricamento…</p>
      : !state.items.length && !state.error
        ? <div className="empty-state"><p>{filtered ? 'Nessun esercizio corrisponde alla ricerca.' : courseId ? 'Il corso non ha ancora esercizi. Puoi scriverne di nuovi o collegare quelli del tuo archivio.' : 'L\'archivio è vuoto.'}</p>{!filtered && <a className="button" href={`${base}/nuovo`}>Scrivi il primo esercizio</a>}</div>
        : <section><ul className="link-list">{state.items.map(item => <li key={item.id}><a href={exerciseHref(item.id, courseId)}>
            <strong>{item.title}</strong>
            <span>{KIND_NAMES[item.kind]}{item.points ? ` · ${pointsText(item.points)}` : ''} · {item.variantCount === 1 ? '1 variante' : `${item.variantCount} varianti`} · {formatDateTime(item.updatedAt)}</span>
            <span aria-hidden="true">›</span></a></li>)}</ul></section>}
  </>;
}

export const emptyVariant = (kind: ExerciseKind): ExerciseVariant => kind === 'OPEN'
  ? { text: '', options: [], correct: null, solution: '' }
  : { text: '', options: ['', '', '', ''], correct: 0, solution: null };

/** Varianti adattate a un altro tipo: il testo resta, risposte o soluzione si azzerano. */
export function convertVariants(variants: ExerciseVariant[], kind: ExerciseKind): ExerciseVariant[] {
  return variants.map(variant => kind === 'OPEN'
    ? { text: variant.text, options: [], correct: null, solution: '' }
    : { text: variant.text, options: ['', '', '', ''], correct: 0, solution: null });
}

/** Contenuto che il cambio di tipo farebbe perdere, per chiedere conferma. */
function lostByConversion(variants: ExerciseVariant[], kind: ExerciseKind): string {
  if (kind === 'OPEN') return variants.some(variant => variant.options.some(option => option.trim())) ? 'le risposte' : '';
  return variants.some(variant => (variant.solution ?? '').trim()) ? 'le soluzioni' : '';
}

/** Scelta del tipo di esercizio; cambiarlo adatta le varianti, previa conferma se si perde del contenuto. */
export function KindSelect({ kind, variants, disabled, onChange }: {
  kind: ExerciseKind; variants: ExerciseVariant[]; disabled?: boolean; onChange: (kind: ExerciseKind, variants: ExerciseVariant[]) => void;
}) {
  function choose(next: ExerciseKind) {
    if (next === kind) return;
    const lost = lostByConversion(variants, next);
    if (lost && !window.confirm(`Passando a ${KIND_NAMES[next].toLowerCase()} si perdono ${lost} di tutte le varianti; il testo resta. Continuare?`)) return;
    onChange(next, convertVariants(variants, next));
  }
  return <label>Tipo<select value={kind} disabled={disabled} onChange={event => choose(event.target.value as ExerciseKind)}>
    <option value="CHOICE">{KIND_NAMES.CHOICE}</option><option value="OPEN">{KIND_NAMES.OPEN}</option>
  </select></label>;
}

/** Errori dei campi senza quelli del campo indicato e dei suoi sottocampi, che l'utente sta correggendo. */
export function withoutErrors(errors: Record<string, string>, field: string): Record<string, string> {
  return Object.fromEntries(Object.entries(errors).filter(([key]) => key !== field && !key.startsWith(`${field}.`)));
}

function fieldLabel(field: string) {
  if (field === 'text') return 'Testo';
  if (field === 'solution') return 'Soluzione';
  const option = /^options\.(\d+)$/.exec(field);
  return option ? `Risposta ${LETTERS[Number(option[1])]}` : field;
}

/** Anteprima Typst di una variante, aggiornata poco dopo l'ultima modifica. */
export function Preview({ variant, onIssues, empty = 'Scrivi il testo per vedere l\'anteprima.' }: { variant: ExerciseVariant; onIssues: (issues: TypstIssue[]) => void; empty?: string }) {
  const [preview, setPreview] = useState<TypstPreview | null>(null);
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState('');
  const sequence = useRef(0);
  const key = JSON.stringify([variant.text, variant.options, variant.correct]);
  const report = useRef(onIssues);
  report.current = onIssues;

  useEffect(() => {
    if (!variant.text.trim()) { setPreview(null); report.current([]); return; }
    const current = ++sequence.current;
    setPending(true);
    const timer = setTimeout(() => {
      graphql<{ exercisePreview: TypstPreview }>(operations.exercisePreview, { variant: { text: variant.text, options: variant.options, correct: variant.correct } }).then(
        data => { if (current === sequence.current) { setPreview(data.exercisePreview); setFailure(''); report.current(data.exercisePreview.errors); } },
        error => { if (current === sequence.current) setFailure(message(error, 'Anteprima non disponibile.')); },
      ).finally(() => { if (current === sequence.current) setPending(false); });
    }, 500);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (!variant.text.trim()) return <div className="preview empty"><p>{empty}</p></div>;
  return <div className={pending ? 'preview pending' : 'preview'} aria-live="polite">
    {failure && <p role="alert" className="error">{failure}</p>}
    {preview?.errors.length ? <ul className="typst-errors">{preview.errors.map((issue, index) =>
      <li key={index}><strong>{fieldLabel(issue.field)}{issue.line ? `, riga ${issue.line}` : ''}:</strong> {issue.message}</li>)}</ul> : null}
    {/* SVG mostrato come immagine: il contenuto non entra nel DOM della pagina. */}
    {preview?.pages.map((page, index) => <img key={index} alt={`Anteprima, pagina ${index + 1}`} src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(page)}`} />)}
  </div>;
}

export function OpenVariantEditor({ variant, index, count, errors, locked = false, removable = !locked, onChange, onDuplicate, onRemove }: {
  variant: ExerciseVariant; index: number; count: number; errors: Record<string, string>;
  /** Variante usata da varianti del compito con elaborati: niente risposte aggiunte o tolte. */
  locked?: boolean;
  /** La variante si può eliminare (nei compiti con varianti generate, soltanto in fondo). */
  removable?: boolean;
  onChange: (variant: ExerciseVariant) => void; onDuplicate: () => void; onRemove: () => void;
}) {
  const [issues, setIssues] = useState<TypstIssue[]>([]);
  const [solutionIssues, setSolutionIssues] = useState<TypstIssue[]>([]);
  const prefix = `variants.${index}`;
  const solution = variant.solution ?? '';
  return <section className="variant">
    <div className="variant-heading"><h2>{count > 1 ? `Variante ${index + 1}` : 'Testo e soluzione'}</h2>
      <div className="actions">
        <button type="button" className="secondary small" onClick={onDuplicate}>Duplica variante</button>
        {count > 1 && removable && <button type="button" className="secondary small danger" onClick={onRemove}>Elimina variante</button>}
      </div></div>
    <div className="variant-body">
      <div className="variant-fields">
        <label><span>Testo<Required /></span><textarea className={errors[`${prefix}.text`] || issues.length ? 'typst invalid' : 'typst'} rows={8} value={variant.text} onChange={event => onChange({ ...variant, text: event.target.value })} spellCheck={false} /></label>
        {errors[`${prefix}.text`] && <p className="field-error">{errors[`${prefix}.text`]}</p>}
      </div>
      <Preview variant={variant} onIssues={setIssues} />
    </div>
    <div className="variant-body">
      <div className="variant-fields">
        <label>Soluzione <small>(non stampata nel compito)</small><textarea className={errors[`${prefix}.solution`] || solutionIssues.length ? 'typst invalid' : 'typst'} rows={8} value={solution}
          onChange={event => onChange({ ...variant, solution: event.target.value })} spellCheck={false} /></label>
        {errors[`${prefix}.solution`] && <p className="field-error">{errors[`${prefix}.solution`]}</p>}
      </div>
      <Preview variant={{ text: solution, options: [], correct: null, solution: null }} onIssues={setSolutionIssues} empty="Nessuna soluzione." />
    </div>
  </section>;
}

export function VariantEditor({ variant, index, count, errors, locked = false, removable = !locked, onChange, onDuplicate, onRemove }: {
  variant: ExerciseVariant; index: number; count: number; errors: Record<string, string>;
  /** Variante usata da varianti del compito con elaborati: niente risposte aggiunte o tolte. */
  locked?: boolean;
  /** La variante si può eliminare (nei compiti con varianti generate, soltanto in fondo). */
  removable?: boolean;
  onChange: (variant: ExerciseVariant) => void; onDuplicate: () => void; onRemove: () => void;
}) {
  const [issues, setIssues] = useState<TypstIssue[]>([]);
  const prefix = `variants.${index}`;
  const invalid = (field: string) => Boolean(errors[`${prefix}.${field}`]) || issues.some(issue => issue.field === field);
  const setOption = (position: number, value: string) => onChange({ ...variant, options: variant.options.map((item, current) => current === position ? value : item) });
  const removeOption = (position: number) => onChange({
    ...variant, options: variant.options.filter((_, current) => current !== position),
    correct: variant.correct === position ? 0 : (variant.correct ?? 0) > position ? (variant.correct ?? 0) - 1 : variant.correct,
  });
  return <section className="variant">
    <div className="variant-heading"><h2>{count > 1 ? `Variante ${index + 1}` : 'Testo e risposte'}</h2>
      <div className="actions">
        <button type="button" className="secondary small" onClick={onDuplicate}>Duplica variante</button>
        {count > 1 && removable && <button type="button" className="secondary small danger" onClick={onRemove}>Elimina variante</button>}
      </div></div>
    <div className="variant-body">
      <div className="variant-fields">
        <label><span>Testo<Required /></span><textarea className={invalid('text') ? 'typst invalid' : 'typst'} rows={6} value={variant.text} onChange={event => onChange({ ...variant, text: event.target.value })} spellCheck={false} /></label>
        {errors[`${prefix}.text`] && <p className="field-error">{errors[`${prefix}.text`]}</p>}
        <fieldset className="options"><legend>Risposte <small>(seleziona quella corretta)</small></legend>
          {variant.options.map((option, position) => <div key={position} className={position === variant.correct ? 'option correct' : 'option'}>
            <label className="option-letter" title="Risposta corretta">
              <input type="radio" name={`correct-${index}`} checked={position === variant.correct} onChange={() => onChange({ ...variant, correct: position })} />
              {LETTERS[position]}
            </label>
            <textarea className={invalid(`options.${position}`) ? 'typst invalid' : 'typst'} rows={1} value={option} aria-label={`Risposta ${LETTERS[position]}`}
              onChange={event => setOption(position, event.target.value)} spellCheck={false} />
            {!locked && <button type="button" className="icon-button" aria-label={`Elimina risposta ${LETTERS[position]}`} disabled={variant.options.length <= 2} onClick={() => removeOption(position)}>✕</button>}
          </div>)}
          {errors[`${prefix}.options`] && <p className="field-error">{errors[`${prefix}.options`]}</p>}
          {variant.options.map((_, position) => errors[`${prefix}.options.${position}`] && <p key={position} className="field-error">{errors[`${prefix}.options.${position}`]}</p>)}
          {!locked && variant.options.length < MAX_OPTIONS && <button type="button" className="secondary small" onClick={() => onChange({ ...variant, options: [...variant.options, ''] })}>+ Risposta</button>}
        </fieldset>
      </div>
      <Preview variant={variant} onIssues={setIssues} />
    </div>
  </section>;
}

/** Elenco di revisioni di un esercizio, dalla più recente, con anteprima a richiesta. */
export function RevisionList({ revisions, currentId, currentLabel, action, busy, onAction }: {
  revisions: ExerciseRevision[]; currentId: string; currentLabel: string;
  action?: string; busy?: boolean; onAction?: (revision: ExerciseRevision) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  return <ol className="revision-list">{revisions.map(revision => {
    const current = revision.id === currentId;
    return <li key={revision.id} className={current ? 'revision current' : 'revision'}>
      <div className="revision-row">
        <div><strong>{revision.title}</strong>{current && <span className="badge">{currentLabel}</span>}
          <small>{formatDateTime(revision.createdAt)}{revision.author ? ` · ${revision.author}` : ''}{revision.points ? ` · ${pointsText(revision.points)}` : ''}</small>
          {revision.exams.length > 0 && <small>Usata in: {revision.exams.map((exam, index) => <span key={exam.examId}>{index > 0 && ', '}<a href={examHref(exam.courseId, exam.examId)}>{exam.title}</a></span>)}</small>}
        </div>
        <div className="actions">
          <button type="button" className="secondary small" aria-expanded={open === revision.id} onClick={() => setOpen(value => value === revision.id ? null : revision.id)}>{open === revision.id ? 'Nascondi' : 'Anteprima'}</button>
          {action && onAction && !current && <button type="button" className="small" disabled={busy} onClick={() => onAction(revision)}>{action}</button>}
        </div>
      </div>
      {open === revision.id && <div className="exam-previews">{revision.variants.map((variant, index) => <div key={index}>
        {revision.variants.length > 1 && <h3>Variante {index + 1}</h3>}
        <Preview variant={variant} onIssues={() => {}} />
        {variant.solution && <><h3>Soluzione</h3><Preview variant={{ text: variant.solution, options: [], correct: null, solution: null }} onIssues={() => {}} /></>}
      </div>)}</div>}
    </li>;
  })}</ol>;
}

/** Revisioni più recenti di quella attuale: le discendenti nell'elenco, dalla più recente. */
function newerRevisions(revisions: ExerciseRevision[], currentId: string) {
  const parents = new Map(revisions.map(revision => [revision.id, revision.parentId]));
  const descends = (id: string) => {
    for (let parent = parents.get(id); parent; parent = parents.get(parent)) if (parent === currentId) return true;
    return false;
  };
  return revisions.filter(revision => descends(revision.id));
}

function History({ exerciseId, currentId, currentLabel, busy, onUse }: {
  exerciseId: string; currentId: string; currentLabel: string; busy: boolean; onUse: (revision: ExerciseRevision) => void;
}) {
  const [revisions, setRevisions] = useState<ExerciseRevision[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    graphql<{ exerciseHistory: ExerciseRevision[] }>(operations.exerciseHistory, { id: exerciseId }).then(
      data => { if (active) { setRevisions(data.exerciseHistory); setError(''); } },
      failure => { if (active) setError(message(failure, 'Storia non disponibile.')); },
    );
    return () => { active = false; };
  }, [exerciseId, currentId]);
  const newer = revisions ? newerRevisions(revisions, currentId) : [];
  return <section className="exercise-history">
    <h2>Versioni</h2>
    <p className="hint">Ogni salvataggio con modifiche crea una nuova versione; le precedenti restano disponibili ai compiti che le usano. Sono elencate anche le versioni ricavate nei tuoi compiti: «Usa questa versione» le rende la versione {currentLabel}, senza cambiare i compiti.</p>
    {newer.length > 0 && <div role="note" className="review-notes pending">
      <p><strong>{newer.length === 1 ? 'C\'è una versione più recente' : `Ci sono ${newer.length} versioni più recenti`}</strong> di quella {currentLabel},
        per esempio ritoccate in un compito: l'ultima è del {formatDateTime(newer[0].createdAt)}{newer[0].author ? `, di ${newer[0].author}` : ''}.</p>
      <p><button type="button" className="small" disabled={busy} onClick={() => onUse(newer[0])}>Usa la più recente</button></p>
    </div>}
    {error && <p role="alert" className="error">{error}</p>}
    {revisions === null ? !error && <p role="status">Caricamento…</p>
      : <RevisionList revisions={revisions} currentId={currentId} currentLabel={currentLabel} action="Usa questa versione" busy={busy} onAction={onUse} />}
  </section>;
}

/** Collega l'esercizio a un altro contenitore: l'archivio personale o gli esercizi di un altro corso. */
function LinkDialog({ exercise, onClose }: { exercise: Exercise; onClose: () => void }) {
  const courses = useList<Course>(operations.courses, 'courses', null, 0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [linked, setLinked] = useState<{ href: string; label: string } | null>(null);
  const targets: { courseId: string | null; label: string }[] = [
    ...(exercise.courseId ? [{ courseId: null, label: 'Il tuo archivio personale' }] : []),
    ...courses.items.filter(course => course.id !== exercise.courseId).map(course => ({ courseId: course.id, label: `${course.name} · ${courseDetails(course)}` })),
  ];
  async function link(courseId: string | null, label: string) {
    setPending(true); setError('');
    try {
      const data = await graphql<{ linkExercise: MutationResult<{ exercise: Exercise | null }> }>(operations.linkExercise, { input: { id: exercise.id, courseId } });
      const result = requireSuccess(data.linkExercise);
      if (!result.exercise) throw new Error('Esercizio non restituito dal server.');
      setLinked({ href: exerciseHref(result.exercise.id, courseId), label });
    } catch (failure) { setError(message(failure, 'Collegamento non riuscito.')); }
    finally { setPending(false); }
  }
  return <Dialog title={`Collega «${exercise.title}»`} onClose={() => { if (!pending) onClose(); }}>
    <p className="hint">L'esercizio viene aggiunto alla destinazione senza copiarlo. Da lì in poi le modifiche fatte in un posto creano una nuova versione soltanto lì; le altre versioni restano consultabili nell'elenco delle versioni.</p>
    {error && <p role="alert" className="error">{error}</p>}
    {linked ? <p role="status">Collegato a {linked.label}. <a href={linked.href}>Apri ›</a></p>
      : courses.loading ? <p role="status">Caricamento…</p>
        : courses.error ? <p role="alert" className="error">{courses.error}</p>
          : !targets.length ? <p className="muted-text">Non ci sono altri corsi a cui collegarlo.</p>
            : <ul className="pick-list">{targets.map(target => <li key={target.courseId ?? 'personal'}>
                <button type="button" className="secondary" disabled={pending} onClick={() => void link(target.courseId, target.label)}>{target.label}</button></li>)}</ul>}
    <div className="dialog-actions"><button type="button" className="secondary" disabled={pending} onClick={onClose}>Chiudi</button></div>
  </Dialog>;
}

export function ExerciseEditor({ exerciseId, newKind = 'CHOICE', courseId = null }: { exerciseId: string | null; newKind?: ExerciseKind; courseId?: string | null }) {
  const [loaded, setLoaded] = useState<Exercise | null>(null);
  const [loadError, setLoadError] = useState('');
  const [notFound, setNotFound] = useState(false);
  const [title, setTitle] = useState('');
  const [points, setPoints] = useState('');
  const [variants, setVariants] = useState<ExerciseVariant[]>(exerciseId ? [] : [emptyVariant(newKind)]);
  const [kind, setKind] = useState<ExerciseKind>(newKind);
  const [linking, setLinking] = useState(false);
  // Il contenitore è quello dell'esercizio caricato; per un nuovo esercizio quello dell'indirizzo.
  const container = exerciseId ? loaded?.courseId ?? null : courseId;
  const listHref = exercisesHref(container);
  const [dirty, setDirty] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState(() => {
    if (exerciseId && justCreated === exerciseId) { justCreated = null; return 'Esercizio creato.'; }
    return '';
  });
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    if (!exerciseId) return;
    let active = true;
    setLoadError(''); setNotFound(false);
    graphql<{ exercise: Exercise }>(operations.exercise, { id: exerciseId }).then(
      data => {
        if (!active) return;
        setLoaded(data.exercise); setTitle(data.exercise.title); setPoints(data.exercise.points ?? ''); setKind(data.exercise.kind);
        setVariants(data.exercise.variants.map(({ text, options, correct, solution }) => ({ text, options, correct, solution })));
        setDirty(false);
      },
      failure => { if (active) { const text = message(failure, 'Caricamento non riuscito.'); if (/non trovato/i.test(text)) setNotFound(true); else setLoadError(text); } },
    );
    return () => { active = false; };
  }, [exerciseId, revision]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  // Un errore resta visibile finché il campo non cambia: anche quando il browser blocca l'invio
  // (campo obbligatorio vuoto) non deve restare il messaggio di un salvataggio precedente.
  function edited(field: string) {
    setDirty(true); setNotice('');
    const remaining = withoutErrors(errors, field);
    setErrors(remaining);
    setError(Object.values(remaining).join(' '));
  }
  function change(next: ExerciseVariant[], field = 'variants') { setVariants(next); edited(field); }
  useLeaveGuard(dirty, 'Ci sono modifiche non salvate. Uscire comunque?');
  const courses = useList<Course>(operations.courses, 'courses', null, 0);
  const course = container ? courses.items.find(item => item.id === container) : undefined;
  const heading = exerciseId ? loaded?.title || LOADING : `Nuovo esercizio a ${kind === 'OPEN' ? 'risposta aperta' : 'risposta multipla'}`;
  useBreadcrumbs([
    ...(container ? [{ label: course ? courseLabel(course) : LOADING, href: courseHref(container) }, { label: 'Esercizi del corso', href: listHref }]
      : [{ label: 'Esercizi personali', href: listHref }]),
    { label: heading },
  ]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError(''); setErrors({}); setNotice('');
    try {
      const input = { id: exerciseId, title, variants, kind, points: kind === 'OPEN' ? points : null, courseId: exerciseId ? null : courseId };
      const data = await graphql<{ saveExercise: MutationResult<{ exercise: Exercise | null }> }>(operations.saveExercise, { input });
      const result = data.saveExercise;
      if (result.errors.length) {
        setErrors(Object.fromEntries(result.errors.map(item => [item.field, item.message])));
        setError(result.errors.map(item => item.message).join(' '));
        return;
      }
      if (!result.exercise) throw new Error('Esercizio non restituito dal server.');
      setDirty(false);
      setNotice('Esercizio salvato.');
      if (!exerciseId) { justCreated = result.exercise.id; window.location.replace(exerciseHref(result.exercise.id, result.exercise.courseId)); }
      else { setLoaded(result.exercise); setTitle(result.exercise.title); setPoints(result.exercise.points ?? ''); setKind(result.exercise.kind); }
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }

  async function useRevision(target: ExerciseRevision) {
    if (!exerciseId) return;
    if (dirty && !window.confirm('Ci sono modifiche non salvate, che andranno perse. Continuare?')) return;
    setPending(true); setError(''); setErrors({}); setNotice('');
    try {
      const data = await graphql<{ setExerciseRevision: MutationResult<{ exercise: Exercise | null }> }>(operations.setExerciseRevision, { input: { id: exerciseId, revisionId: target.id } });
      const result = requireSuccess(data.setExerciseRevision);
      if (!result.exercise) throw new Error('Esercizio non restituito dal server.');
      const exercise = result.exercise;
      setLoaded(exercise); setTitle(exercise.title); setPoints(exercise.points ?? ''); setKind(exercise.kind);
      setVariants(exercise.variants.map(({ text, options, correct, solution }) => ({ text, options, correct, solution })));
      setDirty(false);
      setNotice(`Ora si usa la versione del ${formatDateTime(target.createdAt)}.`);
    } catch (failure) { setError(message(failure, 'Cambio di versione non riuscito.')); }
    finally { setPending(false); }
  }

  async function remove() {
    if (!exerciseId || !window.confirm(`Togliere l'esercizio «${loaded?.title ?? title}» ${container ? 'dagli esercizi del corso' : 'dall\'archivio'}? Le sue versioni restano disponibili ai compiti che le usano, che non cambiano.`)) return;
    setPending(true); setError('');
    try {
      const data = await graphql<{ deleteExercise: MutationResult<object> }>(operations.deleteExercise, { id: exerciseId });
      requireSuccess(data.deleteExercise);
      setDirty(false);
      window.location.hash = listHref;
    } catch (failure) { setError(message(failure, 'Eliminazione non riuscita.')); setPending(false); }
  }

  const EditorFor = kind === 'OPEN' ? OpenVariantEditor : VariantEditor;
  if (notFound) return <NotFound text="Esercizio non trovato." />;
  if (loadError) return <LoadError text={loadError} onRetry={() => setRevision(value => value + 1)} />;
  if (exerciseId && !loaded) return <p role="status">Caricamento…</p>;

  return <form onSubmit={save} className="exercise-editor">
    <div className="page-heading"><div>
      <PageDetails title={heading}>{KIND_NAMES[kind]}{container ? ' · esercizio del corso' : ' · archivio personale'}</PageDetails>
      <p>Testi in <a href="https://typst.app/docs/reference/math/" target="_blank" rel="noreferrer">Typst</a>: formule tra <code>$…$</code>, per esempio <code>$sqrt(2)$</code>, <code>$integral_0^1 f(x) dif x$</code>. Pacchetti disponibili: <code>@preview/cetz:0.5.3</code>, <code>@preview/cetz-plot:0.1.4</code>.</p></div></div>
    <RequiredLegend />
    <div className="title-row">
      <label><span>Titolo<Required /></span><input value={title} onChange={event => { setTitle(event.target.value); edited('title'); }} required maxLength={200} autoFocus={!exerciseId} className={errors.title ? 'invalid' : undefined} /></label>
      <KindSelect kind={kind} variants={variants} disabled={pending} onChange={(next, converted) => {
        setKind(next); setVariants(converted); if (next === 'CHOICE') setPoints(''); edited('variants'); }} />
      {kind === 'OPEN' && <label>Punteggio massimo<input value={points} onChange={event => { setPoints(event.target.value); edited('points'); }} inputMode="decimal" className={errors.points ? 'invalid' : undefined} /></label>}
    </div>
    {loaded && kind !== loaded.kind && <p className="hint">Al salvataggio il cambio di tipo crea una nuova versione; le precedenti restano ai compiti che le usano.</p>}
    {variants.map((variant, index) => <EditorFor key={index} variant={variant} index={index} count={variants.length} errors={errors}
      onChange={next => change(variants.map((item, current) => current === index ? next : item), `variants.${index}`)}
      onDuplicate={() => change([...variants.slice(0, index + 1), { ...variant, options: [...variant.options] }, ...variants.slice(index + 1)])}
      onRemove={() => { if (window.confirm(`Eliminare la variante ${index + 1}?`)) change(variants.filter((_, current) => current !== index)); }} />)}
    <button type="button" className="secondary" onClick={() => change([...variants, emptyVariant(kind)])}>+ Variante</button>
    <div className="save-bar">
      {error && <p role="alert" className="error">{error}</p>}
      <span role="status" className="notice">{pending ? 'Salvataggio…' : notice || (dirty ? 'Modifiche non salvate' : '')}</span>
      <span className="spacer" />
      {exerciseId && loaded && <button type="button" className="secondary" disabled={pending} onClick={() => setLinking(true)}>Collega…</button>}
      {exerciseId && <button type="button" className="secondary danger" disabled={pending} onClick={() => void remove()}>{container ? 'Togli dal corso' : 'Togli dall\'archivio'}</button>}
      <button disabled={pending}>Salva esercizio</button>
    </div>
    {exerciseId && loaded && <History exerciseId={exerciseId} currentId={loaded.revisionId} currentLabel={container ? 'nel corso' : 'nell\'archivio'}
      busy={pending} onUse={revision => void useRevision(revision)} />}
    {linking && loaded && <LinkDialog exercise={loaded} onClose={() => setLinking(false)} />}
  </form>;
}
