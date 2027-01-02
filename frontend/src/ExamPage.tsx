import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, mutateExam, operations, requireSuccess } from './api';
import type { ExamMutation } from './api';
import type { Course, CourseTable, Exam, ExamExercise, ExamVariant, ExamScan, ExamTemplate, ExerciseKind, ExerciseRevision, ExerciseSummary, ExerciseVariant, MutationResult } from './api';
import Dialog from './Dialog';
import { KIND_NAMES, KindSelect, OpenVariantEditor, Preview, RevisionList, VariantEditor, emptyVariant, exerciseHref, exercisesHref, withoutErrors } from './Exercises';
import { LOADING, useBreadcrumbs } from './breadcrumbs';
import { LoadError, NotFound, courseHref, courseCrumb, downloadFile, formatDate, formatDateTime, message, scanHref, tableHref, useList, Required, RequiredLegend } from './common';
import SubmissionList from './SubmissionList';
import { ExamPublication, publishExam } from './Publication';
import { stableRead, useLiveUpdates } from './live';


const variantsLabel = (count: number) => count === 1 ? '1 variante' : `${count} varianti`;
const pointsLabel = (points: string) => points === '1' ? '1 punto' : `${points} punti`;
const TEMPLATE_NAMES: Record<ExamTemplate, string> = { A4: 'A4 risposta multipla', A3: 'A3 due esercizi aperti', A3_THREE: 'A3 tre esercizi aperti', A4_OPEN: 'A4 due esercizi aperti', A4_TWO_PARTS: 'A4 quattro esercizi aperti in due parti', A3_TWO_PARTS: 'A3 quattro esercizi aperti in due parti', A4_LIST: 'A4 elenco di domande aperte' };
// Disposizione delle pagine dei modelli a esercizi aperti; il modello A4 è a risposta multipla.
const OPEN_HINTS: Record<Exclude<ExamTemplate, 'A4'>, string> = {
  A3: "Pagina 1: intestazione e spazio per l'esercizio 2; pagina 2: esercizio 1, che prosegue nella 3; pagina 4: esercizio 2. Servono esattamente due esercizi a risposta aperta.",
  A3_THREE: 'Pagina 1: intestazione e spazio per continuare gli svolgimenti; pagine 2, 3 e 4: un esercizio ciascuna. Servono esattamente tre esercizi a risposta aperta.',
  A4_OPEN: 'Fronte: intestazione ed esercizio 1; retro: esercizio 2. Servono esattamente due esercizi a risposta aperta.',
  A4_TWO_PARTS: 'Due fogli da consegnare separatamente, ciascuno con tutta l\'intestazione: prima parte con gli esercizi 1 (fronte) e 2 (retro), seconda parte con gli esercizi 3 e 4. Il tempo a disposizione vale per ciascuna parte. Servono esattamente quattro esercizi a risposta aperta.',
  A3_TWO_PARTS: 'Due libretti da consegnare separatamente, ciascuno con tutta l\'intestazione e disposto come nel modello A3 con due esercizi: prima parte con gli esercizi 1 e 2, seconda parte con gli esercizi 3 e 4. Il tempo a disposizione vale per ciascuna parte. Servono esattamente quattro esercizi a risposta aperta.',
  A4_LIST: 'Intestazione e domande una di seguito all\'altra, senza spazio per le risposte, da scrivere su altri fogli; se serve si continua sul retro. Serve almeno un esercizio a risposta aperta.',
};
type Paper = 'a3' | 'a4';
const FLIP_BACK_KEY = 'gradient.flipBack';

function SettingsForm({ exam, tables, onSaved }: { exam: Exam; tables: CourseTable[]; onSaved: (exam: Exam) => void }) {
  const [title, setTitle] = useState(exam.title);
  const [correct, setCorrect] = useState(exam.pointsCorrect);
  const [wrong, setWrong] = useState(exam.pointsWrong);
  const [blank, setBlank] = useState(exam.pointsBlank);
  const [header, setHeader] = useState(exam.header);
  const [duration, setDuration] = useState(exam.durationMinutes?.toString() ?? '');
  const [complement, setComplement] = useState(exam.complementCorrection);
  const [template, setTemplate] = useState<ExamTemplate>(exam.template);
  const [tableId, setTableId] = useState(exam.tableId);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const dirty = title !== exam.title || correct !== exam.pointsCorrect || wrong !== exam.pointsWrong || blank !== exam.pointsBlank || header !== exam.header || duration !== (exam.durationMinutes?.toString() ?? '') || complement !== exam.complementCorrection || template !== exam.template || tableId !== exam.tableId;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError(''); setNotice('');
    try {
      const saved = await mutateExam(operations.updateExam, { input: { id: exam.id, title, pointsCorrect: correct, pointsWrong: wrong, pointsBlank: blank, header, durationMinutes: duration ? Number(duration) : null, complementCorrection: complement, template, tableId } }, 'updateExam');
      // Il server normalizza i numeri (per esempio 0.50 diventa 0,5).
      setTitle(saved.title); setCorrect(saved.pointsCorrect); setWrong(saved.pointsWrong); setBlank(saved.pointsBlank); setHeader(saved.header); setDuration(saved.durationMinutes?.toString() ?? ''); setComplement(saved.complementCorrection); setTemplate(saved.template); setTableId(saved.tableId);
      onSaved(saved);
      setNotice('Impostazioni salvate.');
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }

  return <section className="exam-section">
    <h2>Impostazioni</h2>
    <form onSubmit={submit}>
      {error && <p role="alert" className="error">{error}</p>}
      <fieldset disabled={pending}>
        <RequiredLegend />
        <div className="title-row">
          <label><span>Titolo<Required /></span><input value={title} onChange={event => setTitle(event.target.value)} required maxLength={200} /></label>
          <label>Tempo a disposizione, in minuti<input type="number" value={duration} onChange={event => setDuration(event.target.value)} min={1} max={1440} step={1} /></label>
        </div>
        <label className="template-field">Prova<select value={tableId} onChange={event => setTableId(event.target.value)}>
          {tables.map(table => <option key={table.id} value={table.id}>{table.name}{table.date ? ` (${formatDate(table.date)})` : ''}</option>)}
        </select></label>
        <p className="hint">La data stampata sui fogli è quella della prova e si modifica nella sua pagina. Gli studenti della prova ricevono le varianti personalizzate e sono i candidati per i fogli delle varianti anonime: se il riconoscimento della scrittura è attivo, le scansioni abbinano ogni foglio allo studente che vi ha scritto cognome, nome e matricola. Nella tabella si registrano i risultati degli elaborati.</p>
        {tableId !== exam.tableId && exam.variants.some(variant => variant.personal) && <p className="hint warning" role="status">Le varianti personalizzate già generate restano assegnate agli studenti della prova precedente: le nuove varianti personalizzate saranno per gli studenti della prova scelta che non ne hanno una.</p>}
        <label className="template-field">Modello di stampa<select value={template} onChange={event => setTemplate(event.target.value as ExamTemplate)}>
          <option value="A4">{TEMPLATE_NAMES.A4}: un foglio solo fronte per variante, con lettura ottica</option>
          <option value="A3">{TEMPLATE_NAMES.A3}: un A3 fronte-retro piegato a libretto</option>
          <option value="A3_THREE">{TEMPLATE_NAMES.A3_THREE}: un A3 fronte-retro piegato a libretto</option>
          <option value="A4_OPEN">{TEMPLATE_NAMES.A4_OPEN}: un foglio fronte-retro, un esercizio per facciata</option>
          <option value="A4_TWO_PARTS">{TEMPLATE_NAMES.A4_TWO_PARTS}: due fogli fronte-retro consegnati separatamente</option>
          <option value="A3_TWO_PARTS">{TEMPLATE_NAMES.A3_TWO_PARTS}: due A3 a libretto consegnati separatamente</option>
          <option value="A4_LIST">{TEMPLATE_NAMES.A4_LIST}: un foglio, senza spazio per le risposte</option>
        </select></label>
        {template !== 'A4' && <p className="hint">{OPEN_HINTS[template]}</p>}
        {template === 'A4' && <><div className="points-row">
          <label><span>Punteggio risposta giusta<Required /></span><input value={correct} onChange={event => setCorrect(event.target.value)} required inputMode="decimal" /></label>
          <label><span>Punteggio risposta sbagliata<Required /></span><input value={wrong} onChange={event => setWrong(event.target.value)} required inputMode="decimal" /></label>
          <label><span>Punteggio risposta vuota<Required /></span><input value={blank} onChange={event => setBlank(event.target.value)} required inputMode="decimal" /></label>
        </div>
        <p className="hint">Tempo e punteggi sono stampati in ogni foglio, prima della griglia delle risposte. Il punteggio è uguale per tutti gli esercizi del compito. Sono ammessi decimali e valori negativi, per esempio <code>-0,25</code>.</p>
        <label className="check complement-field"><input type="checkbox" checked={complement} onChange={event => setComplement(event.target.checked)} />
          Correzione con caselle complementari <small>annerire tutte le altre caselle corregge la risposta, annerirle tutte la annulla (da 3 risposte in su); la regola è stampata sul foglio</small></label></>}
        <label className="header-field">Intestazione<textarea className="typst" rows={3} value={header} onChange={event => setHeader(event.target.value)}
          spellCheck={false} /></label>
        <p className="hint">{template !== 'A4'
          ? `Testo Typst stampato in testa ${template === 'A4_TWO_PARTS' || template === 'A3_TWO_PARTS' ? 'al foglio di ciascuna parte' : 'alla pagina 1'}, per esempio brevi istruzioni. Corso, data, titolo, nome, matricola, codice e tempo sono già inclusi.`
          : 'Testo Typst stampato in ogni foglio prima delle domande, per esempio le istruzioni. Corso, data, titolo, codice, tempo e punteggi sono già inclusi.'}</p>
        <div className="form-actions"><span role="status" className="notice">{notice}</span>
          <button disabled={!dirty}>Salva impostazioni</button></div>
      </fieldset>
    </form>
  </section>;
}

function AddExercisesDialog({ exam, onAdded, onClose }: { exam: Exam; onAdded: (exam: Exam) => void; onClose: () => void }) {
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [items, setItems] = useState<ExerciseSummary[] | null>(null);
  const [loadError, setLoadError] = useState('');
  const [chosen, setChosen] = useState<string[]>([]);
  const [kind, setKind] = useState<ExerciseKind | ''>(exam.template !== 'A4' ? 'OPEN' : '');
  // Esercizi del corso del compito oppure archivio personale.
  const [source, setSource] = useState<'course' | 'personal'>('course');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const present = new Set(exam.exercises.map(item => source === 'course' ? item.courseSourceId : item.sourceId));

  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 250);
    return () => clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    let active = true;
    setItems(null);
    graphql<{ exercises: ExerciseSummary[] }>(operations.exercises, { search: query || null, kind: kind || null, courseId: source === 'course' ? exam.courseId : null }).then(
      data => { if (active) { setItems(data.exercises); setLoadError(''); } },
      failure => { if (active) setLoadError(message(failure, 'Caricamento non riuscito.')); },
    );
    return () => { active = false; };
  }, [query, kind, source, exam.courseId]);

  const toggle = (id: string) => setChosen(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id]);

  async function add() {
    setPending(true); setError('');
    try {
      onAdded(await mutateExam(operations.addExamExercises, { input: { examId: exam.id, exerciseIds: chosen } }, 'addExamExercises'));
      onClose();
    } catch (failure) { setError(message(failure, 'Aggiunta non riuscita.')); setPending(false); }
  }

  return <Dialog title="Aggiungi esercizi" wide onClose={() => { if (!pending) onClose(); }}>
    <div className="search-row">
      <label>Da<select value={source} disabled={pending} onChange={event => { setSource(event.target.value as 'course' | 'personal'); setChosen([]); }}>
        <option value="course">Esercizi del corso</option><option value="personal">Archivio personale</option>
      </select></label>
      <label className="search">Cerca<input type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Titolo, testo o risposte" autoFocus /></label>
      <label>Tipo<select value={kind} onChange={event => setKind(event.target.value as ExerciseKind | '')}>
        <option value="">Tutti</option><option value="CHOICE">{KIND_NAMES.CHOICE}</option><option value="OPEN">{KIND_NAMES.OPEN}</option>
      </select></label>
    </div>
    {loadError && <p role="alert" className="error">{loadError}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {items === null ? <p role="status">Caricamento…</p> : !items.length
      ? <p className="muted-text">{query || kind ? 'Nessun esercizio corrisponde alla ricerca.'
          : source === 'course' ? <>Il corso non ha ancora esercizi: scrivili in <a href={exercisesHref(exam.courseId)}>Esercizi del corso</a> o scegli l'archivio personale.</>
            : 'L\'archivio è vuoto: scrivi prima qualche esercizio nella sezione Esercizi.'}</p>
      : <ul className="pick-list">{items.map(item => {
          const already = present.has(item.id);
          return <li key={item.id}><label className="check">
            <input type="checkbox" checked={already || chosen.includes(item.id)} disabled={already || pending} onChange={() => toggle(item.id)} />
            <span><strong>{item.title}</strong> <small>{KIND_NAMES[item.kind]}{item.points ? ` · ${pointsLabel(item.points)}` : ''} · {variantsLabel(item.variantCount)}{already ? ' · già nel compito' : ''}</small></span>
          </label></li>;
        })}</ul>}
    <div className="dialog-actions">
      <span className="notice">{chosen.length ? `${chosen.length} selezionati` : ''}</span>
      <button type="button" disabled={!chosen.length || pending} onClick={() => void add()}>Aggiungi al compito</button>
    </div>
  </Dialog>;
}

function VersionsDialog({ item, examVariants, onChange, onClose }: { item: ExamExercise; examVariants: ExamVariant[]; onChange: (exam: Exam) => void; onClose: () => void }) {
  const locked = examVariants.some(variant => variant.inUse);
  const [revisions, setRevisions] = useState<ExerciseRevision[] | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    graphql<{ examExerciseRevisions: ExerciseRevision[] }>(operations.examExerciseRevisions, { id: item.id }).then(
      data => { if (active) setRevisions(data.examExerciseRevisions); },
      failure => { if (active) setError(message(failure, 'Versioni non disponibili.')); },
    );
    return () => { active = false; };
  }, [item.id]);
  async function choose(revision: ExerciseRevision) {
    const check = reviewRevision(examVariants, item, revision.kind, revision.variants);
    if (check === false) return;
    if (check) { setError(check); return; }
    setPending(true); setError('');
    try {
      onChange(await mutateExam(operations.updateExamExercise, { input: { id: item.id, revisionId: revision.id } }, 'updateExamExercise'));
      onClose();
    } catch (failure) { setError(message(failure, 'Modifica non riuscita.')); setPending(false); }
  }
  return <Dialog title={`Versioni di «${item.title}»`} wide onClose={() => { if (!pending) onClose(); }}>
    <p className="hint">Il compito usa una versione precisa dell'esercizio. Le versioni più recenti, per esempio modificate nell'archivio, non vengono applicate da sole: scegli quale usare.</p>
    {locked && <LockedWarning />}
    {error && <p role="alert" className="error">{error}</p>}
    {revisions === null ? !error && <p role="status">Caricamento…</p>
      : <RevisionList revisions={revisions} currentId={item.revisionId} currentLabel="nel compito" action="Usa questa versione" busy={pending} onAction={revision => void choose(revision)} />}
  </Dialog>;
}

const LOCKED_CONFIRM = 'Il compito ha varianti in uso: la modifica cambia la chiave, i punteggi degli elaborati e le risposte del link pubblico '
  + 'di tutte le varianti, ma non i fogli già stampati o consegnati. Continuare?';

/** Conferma delle modifiche che eliminano le varianti inutilizzate del compito (nessuna è in uso). */
function confirmRelease(exam: Exam, change = 'La modifica') {
  if (!exam.variants.length) return true;
  return window.confirm(`${change} elimina le ${exam.variants.length === 1 ? 'variante generata' : `${exam.variants.length} varianti generate`}, `
    + 'tutte in bozza: andranno generate di nuovo e i fogli già stampati non saranno più validi. Continuare?');
}

/** Varianti del compito per cui l'esercizio, passando a questo tipo e a queste varianti, non va più bene:
 * cambia il tipo, oppure la variante che usano non c'è più o ha un altro numero di risposte (layout_fits nel backend). */
function brokenVariants(examVariants: ExamVariant[], item: ExamExercise, kind: ExerciseKind, variants: { options: string[] }[]) {
  return examVariants.filter(variant => variant.layout.some(entry => entry.exerciseId === item.id
    && (kind !== item.kind || entry.variant >= variants.length || variants[entry.variant].options.length !== entry.options.length)));
}

/** Controllo prima di cambiare la versione di un esercizio del compito: un messaggio d'errore se la modifica non va
 * bene per varianti con elaborati, false se l'utente annulla, null per procedere. Si avvisa soltanto se qualcosa cambia davvero. */
function reviewRevision(examVariants: ExamVariant[], item: ExamExercise, kind: ExerciseKind, variants: { options: string[] }[]): string | false | null {
  const broken = brokenVariants(examVariants, item, kind, variants);
  if (broken.some(variant => variant.inUse)) return 'La modifica non va bene per le varianti del compito con elaborati: si possono cambiare testi e risposta giusta '
    + 'e aggiungere varianti in fondo, ma non cambiare il tipo, togliere varianti usate dai fogli o cambiarne il numero di risposte.';
  if (broken.length) {
    const printed = broken.some(variant => variant.printedAt);
    const codes = broken.map(variant => variant.code).filter(code => code !== null);
    const which = broken.length === 1 && broken[0].code === null ? 'la variante unica senza codice'
      : `${broken.length === 1 ? 'la variante' : `le ${broken.length} varianti`} in bozza ${codes.length <= 10 ? codes.join(', ') : `${codes.slice(0, 10).join(', ')}…`}`;
    if (!window.confirm(`La modifica elimina ${which}, per cui l'esercizio cambia tipo, perde la variante usata o il suo numero di risposte`
      + `${printed ? ': i fogli già stampati non saranno più validi' : ''}. Continuare?`)) return false;
  }
  if (examVariants.some(variant => variant.inUse) && !window.confirm(LOCKED_CONFIRM)) return false;
  return null;
}

/** Avviso per le modifiche agli esercizi di un compito con varianti in uso. */
function LockedWarning() {
  return <div role="note" className="locked-note">
    <p><strong>Il compito ha varianti in uso, cioè con elaborati.</strong> Si possono cambiare testi, risposte, risposta giusta e soluzioni
      e aggiungere varianti in fondo, ma non cambiare il tipo, togliere le varianti usate dai fogli o cambiarne il numero di risposte:
      le varianti del compito conservano variante dell'esercizio e ordine delle risposte.</p>
    <p>Chiave, punteggi delle scansioni e risposte del link pubblico seguono la nuova versione. I fogli già stampati o consegnati,
      compreso quello con il codice QR, restano come sono: ristampando, i fogli nuovi saranno diversi.</p>
  </div>;
}

function ReviseDialog({ item, examVariants, onChange, onClose }: { item: ExamExercise; examVariants: ExamVariant[]; onChange: (exam: Exam) => void; onClose: () => void }) {
  const locked = examVariants.some(variant => variant.inUse);
  // Varianti dell'esercizio usate da varianti del compito con elaborati: risposte bloccate e non eliminabili.
  const used = new Set(examVariants.filter(variant => variant.inUse).flatMap(variant => variant.layout)
    .filter(entry => entry.exerciseId === item.id).map(entry => entry.variant));
  // Con varianti generate le varianti dell'esercizio contano per posizione: si aggiungono e si tolgono soltanto in fondo.
  const positional = examVariants.length > 0;
  const original = item.variants.length;
  const [title, setTitle] = useState(item.title);
  const [points, setPoints] = useState(item.points ?? '');
  const [variants, setVariants] = useState<ExerciseVariant[]>(item.variants.map(({ text, options, correct, solution }) => ({ text, options: [...options], correct, solution })));
  const [kind, setKind] = useState<ExerciseKind>(item.kind);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const Editor = kind === 'OPEN' ? OpenVariantEditor : VariantEditor;
  function edited(field: string) {
    const remaining = withoutErrors(errors, field);
    setErrors(remaining);
    setError(Object.values(remaining).join(' '));
  }
  function change(next: ExerciseVariant[], field = 'variants') { setVariants(next); edited(field); }
  async function submit(event: FormEvent) {
    event.preventDefault();
    const check = reviewRevision(examVariants, item, kind, variants);
    if (check === false) return;
    if (check) { setError(check); return; }
    setPending(true); setError(''); setErrors({});
    try {
      const data = await graphql<{ reviseExamExercise: ExamMutation }>(operations.reviseExamExercise, { input: { id: item.id, title, variants, kind, points: kind === 'OPEN' ? points : null } });
      const result = data.reviseExamExercise;
      if (result.errors.length) {
        setErrors(Object.fromEntries(result.errors.map(entry => [entry.field, entry.message])));
        setError(result.errors.map(entry => entry.message).join(' '));
        setPending(false);
        return;
      }
      if (!result.exam) throw new Error('Compito non restituito dal server.');
      onChange(result.exam);
      onClose();
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); setPending(false); }
  }
  return <Dialog title={`Ritocca «${item.title}» per questo compito`} wide onClose={() => { if (!pending) onClose(); }}>
    <form onSubmit={submit} className="exercise-editor">
      <p className="hint">Il ritocco crea una nuova versione usata soltanto da questo compito: l'esercizio nell'archivio e negli esercizi del corso non cambia.</p>
      {locked && <LockedWarning />}
      {error && <p role="alert" className="error">{error}</p>}
      <fieldset disabled={pending}>
        <RequiredLegend />
        <div className="title-row">
          <label><span>Titolo<Required /></span><input value={title} onChange={event => { setTitle(event.target.value); edited('title'); }} required maxLength={200} /></label>
          <KindSelect kind={kind} variants={variants} disabled={locked} onChange={(next, converted) => { setKind(next); setVariants(converted); if (next === 'CHOICE') setPoints(''); edited('variants'); }} />
          {kind === 'OPEN' && <label>Punteggio massimo<input value={points} onChange={event => { setPoints(event.target.value); edited('points'); }} inputMode="decimal" /></label>}
        </div>
        {positional && <p className="hint">Il compito ha varianti generate, che indicano le varianti dell'esercizio per posizione: le nuove varianti si aggiungono in fondo e si può eliminare soltanto l'ultima.</p>}
        {variants.map((variant, index) => <Editor key={index} variant={variant} index={index} count={variants.length} errors={errors} locked={used.has(index)}
          removable={!used.has(index) && (!positional || index >= original || index === variants.length - 1)}
          onChange={next => change(variants.map((entry, current) => current === index ? next : entry), `variants.${index}`)}
          onDuplicate={() => { const copy = { ...variant, options: [...variant.options] };
            change(positional ? [...variants, copy] : [...variants.slice(0, index + 1), copy, ...variants.slice(index + 1)]); }}
          onRemove={() => change(variants.filter((_, current) => current !== index))} />)}
        <button type="button" className="secondary" onClick={() => change([...variants, emptyVariant(kind)])}>+ Variante</button>
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>Salva per questo compito</button></div>
      </fieldset>
    </form>
  </Dialog>;
}

function ExerciseItem({ item, courseId, index, count, locked, examVariants, busy, onAction, onExam }: {
  item: ExamExercise; courseId: string; index: number; count: number; locked: boolean; examVariants: ExamVariant[]; busy: boolean;
  onAction: (action: 'up' | 'down' | 'remove' | 'fixed') => void; onExam: (exam: Exam) => void;
}) {
  const [open, setOpen] = useState(false);
  const [dialog, setDialog] = useState<'' | 'versions' | 'revise'>('');
  const disabled = locked || busy;
  return <li className="exam-exercise">
    <div className="exam-exercise-row">
      <span className="position">{index + 1}</span>
      <div className="exam-exercise-title"><strong>{item.title}</strong>
        <small>{KIND_NAMES[item.kind]}{item.points ? ` · ${pointsLabel(item.points)}` : ''} · {variantsLabel(item.variants.length)}
          {item.courseSourceId ? <> · <a href={exerciseHref(item.courseSourceId, courseId)}>negli esercizi del corso</a></> : null}
          {item.sourceId ? <> · <a href={exerciseHref(item.sourceId)}>nel tuo archivio</a></> : null}
          {!item.sourceId && !item.courseSourceId ? ' · non presente negli esercizi del corso né nel tuo archivio' : ''}</small>
        {item.newerCount > 0 && <small className="newer-note">{item.newerCount === 1 ? 'È disponibile una versione più recente.' : `Sono disponibili ${item.newerCount} versioni più recenti.`}</small>}</div>
      {item.kind === 'CHOICE' ? <label className="check" title="Le risposte vengono stampate nell'ordine scritto, per esempio con «nessuna delle precedenti».">
        <input type="checkbox" checked={item.fixedOptions} disabled={disabled} onChange={() => onAction('fixed')} />Risposte in ordine fisso</label> : <span />}
      <div className="actions">
        <button type="button" className="secondary small" onClick={() => setOpen(value => !value)} aria-expanded={open}>{open ? 'Nascondi' : 'Anteprima'}</button>
        <div className="order-buttons">
          <button type="button" className="secondary small" aria-label="Sposta su" disabled={disabled || index === 0} onClick={() => onAction('up')}>↑</button>
          <button type="button" className="secondary small" aria-label="Sposta giù" disabled={disabled || index === count - 1} onClick={() => onAction('down')}>↓</button>
        </div>
        <button type="button" className={item.newerCount > 0 ? 'small' : 'secondary small'} disabled={busy} title="Scegli quale versione dell'esercizio usare nel compito" onClick={() => setDialog('versions')}>Versioni</button>
        <button type="button" className="secondary small" disabled={busy} title="Modifica l'esercizio soltanto per questo compito" onClick={() => setDialog('revise')}>Ritocca</button>
        <button type="button" className="secondary small danger" disabled={disabled} onClick={() => onAction('remove')}>Rimuovi</button>
      </div>
    </div>
    {open && <div className="exam-previews">{item.variants.map((variant, position) => <div key={position}>
      {item.variants.length > 1 && <h3>Variante {position + 1}</h3>}
      <Preview variant={variant} onIssues={() => {}} />
      {variant.solution && <><h3>Soluzione</h3><Preview variant={{ text: variant.solution, options: [], correct: null, solution: null }} onIssues={() => {}} /></>}
    </div>)}</div>}
    {dialog === 'versions' && <VersionsDialog item={item} examVariants={examVariants} onChange={onExam} onClose={() => setDialog('')} />}
    {dialog === 'revise' && <ReviseDialog item={item} examVariants={examVariants} onChange={onExam} onClose={() => setDialog('')} />}
  </li>;
}

function ExercisesSection({ exam, onChange }: { exam: Exam; onChange: (exam: Exam) => void }) {
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // Varianti in uso: la struttura degli esercizi è bloccata; varianti soltanto generate: si eliminano cambiandola.
  const locked = exam.variants.some(variant => variant.inUse);
  const generated = !locked && exam.variants.length > 0;

  async function act(item: ExamExercise, index: number, action: 'up' | 'down' | 'remove' | 'fixed') {
    if (action === 'remove' && !window.confirm(`Rimuovere «${item.title}» dal compito? L'esercizio resta nell'archivio.`)) return;
    if (!confirmRelease(exam, action === 'remove' ? 'Rimuovere l\'esercizio' : action === 'fixed' ? 'Cambiare l\'ordine delle risposte' : 'Cambiare l\'ordine degli esercizi')) return;
    setBusy(true); setError('');
    try {
      if (action === 'up' || action === 'down') {
        const ids = exam.exercises.map(exercise => exercise.id);
        const target = action === 'up' ? index - 1 : index + 1;
        [ids[index], ids[target]] = [ids[target], ids[index]];
        onChange(await mutateExam(operations.reorderExamExercises, { input: { examId: exam.id, exerciseIds: ids } }, 'reorderExamExercises'));
      } else if (action === 'remove') {
        onChange(await mutateExam(operations.removeExamExercise, { id: item.id }, 'removeExamExercise'));
      } else {
        onChange(await mutateExam(operations.updateExamExercise, { input: { id: item.id, fixedOptions: !item.fixedOptions } }, 'updateExamExercise'));
      }
    } catch (failure) { setError(message(failure, 'Modifica non riuscita.')); }
    finally { setBusy(false); }
  }

  return <section className="exam-section">
    <div className="section-heading"><h2>Esercizi</h2>
      <button type="button" disabled={locked || busy} onClick={() => { if (confirmRelease(exam, 'Aggiungere esercizi')) setAdding(true); }}>+ Aggiungi dall'archivio</button></div>
    {locked && <p className="locked-note">Il compito ha varianti in uso, cioè con elaborati: gli esercizi non si aggiungono, tolgono o riordinano. Con «Ritocca» e «Versioni» si possono ancora correggere testi e risposte e aggiungere varianti.</p>}
    {generated && <p className="hint">Il compito ha varianti in bozza: aggiungendo, togliendo o riordinando gli esercizi vengono eliminate.</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {!exam.exercises.length
      ? <p className="muted-text">Nessun esercizio. Aggiungili dall'archivio: il compito usa la versione attuale di ciascuno, che non cambia se poi modifichi l'archivio.</p>
      : <>
        <ol className="exam-exercises">{exam.exercises.map((item, index) => <ExerciseItem key={item.id} item={item} courseId={exam.courseId} index={index} count={exam.exercises.length}
          locked={locked} examVariants={exam.variants} busy={busy} onAction={action => void act(item, index, action)} onExam={onChange} />)}</ol>
        <p className="hint">Nei fogli l'ordine degli esercizi a risposta multipla e delle loro risposte viene permutato per ogni variante; gli esercizi a risposta aperta seguono in quest'ordine, che è quello di riferimento.</p>
      </>}
    {adding && <AddExercisesDialog exam={exam} onAdded={onChange} onClose={() => setAdding(false)} />}
  </section>;
}

/** Rotella di attesa, nei pulsanti e nei messaggi di attesa. */
function Spinner() {
  return <span className="spinner" aria-hidden="true" />;
}

/** Messaggio di attesa con i secondi trascorsi, perché un'operazione lunga non sembri bloccata. */
function Waiting({ text }: { text: string }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return <p role="status" className="waiting"><Spinner />{text}{seconds > 0 && <span className="waiting-time"> {seconds} s</span>}</p>;
}

/** Composizione di una variante: numero dell'esercizio nell'ordine di riferimento e, se ne ha più d'una, la variante. */
function compositionOf(exam: Exam, variant: ExamVariant) {
  const positions = new Map(exam.exercises.map((item, index) => [item.id, index + 1]));
  const counts = new Map(exam.exercises.map(item => [item.id, item.variants.length]));
  return variant.layout.map(item => {
    const position = positions.get(item.exerciseId) ?? '?';
    return (counts.get(item.exerciseId) ?? 1) > 1 ? `${position}.${item.variant + 1}` : String(position);
  }).join(' ');
}

const variantsText = (count: number) => count === 1 ? '1 variante' : `${count} varianti`;

const variantCount = (count: number) => count === 1 ? '1 variante' : `${count} varianti`;

function VariantsSection({ exam, tables, onChange }: { exam: Exam; tables: CourseTable[]; onChange: (exam: Exam) => void }) {
  const linked = tables.find(table => table.id === exam.tableId) ?? null;
  const [mode, setMode] = useState<'personal' | 'anonymous'>('anonymous');
  const [count, setCount] = useState('30');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState<string[]>([]);
  // Download in corso: PDF di tutte le varianti, delle sole da stampare o sorgente Typst.
  const [printing, setPrinting] = useState<'all' | 'unprinted' | 'typst' | null>(null);
  const [paper, setPaper] = useState<Paper>('a3');
  const [showList, setShowList] = useState(false);
  // Retro capovolto: dipende dalla stampante, quindi il browser ricorda la scelta per tutti i compiti.
  const [flipBack, setFlipBack] = useState(() => localStorage.getItem(FLIP_BACK_KEY) === 'true');
  const open = exam.template !== 'A4';
  // Libretto A3: si sceglie il formato del PDF.
  const booklet = exam.template === 'A3' || exam.template === 'A3_THREE' || exam.template === 'A3_TWO_PARTS';
  const coded = exam.variants.filter(variant => variant.code !== null);
  const single = exam.variants.length === 1 && coded.length === 0 ? exam.variants[0] : null;
  const printable = coded.length > 0 || (open && exam.exercises.length > 0);
  // Definitive: con elaborati, nell'elenco degli elaborati. In bozza: stampate (con le posizioni delle caselle) o da stampare.
  const definitive = coded.filter(variant => variant.inUse);
  const printed = coded.filter(variant => !variant.inUse && variant.printedAt);
  const unprinted = coded.filter(variant => !variant.inUse && !variant.printedAt);


  // Studenti della tabella senza una variante personalizzata: quelli che la generazione creerebbe.
  const [tableRows, setTableRows] = useState<string[] | null>(null);
  useEffect(() => {
    let active = true;
    graphql<{ studentRows: { id: string }[] }>(operations.scanStudents, { tableId: exam.tableId }).then(
      data => { if (active) setTableRows(data.studentRows.map(row => row.id)); }, () => { if (active) setTableRows(null); });
    return () => { active = false; };
  }, [exam.tableId, exam.variants.length]);
  // Numero proposto di varianti anonime: gli studenti della tabella più 10 di scorta, arrotondati alla decina
  // superiore, finché non lo si cambia a mano.
  const countEdited = useRef(false);
  useEffect(() => { if (tableRows !== null && !countEdited.current) setCount(String(Math.ceil((tableRows.length + 10) / 10) * 10)); }, [tableRows]);
  const withVariant = new Set(exam.variants.map(variant => variant.rowId).filter(Boolean));
  const toGenerate = tableRows === null ? null : tableRows.filter(id => !withVariant.has(id)).length;
  const personalLabel = toGenerate === null ? '' : toGenerate === 0 ? ' (tutti hanno già una variante)'
    : toGenerate === tableRows!.length ? ` (${toGenerate === 1 ? '1 studente' : `${toGenerate} studenti`})`
    : ` (${toGenerate === 1 ? '1 studente' : `${toGenerate} studenti`} senza variante su ${tableRows!.length})`;

  async function run(action: () => Promise<void>, failureText: string) {
    setPending(true); setError(''); setNotice([]);
    try { await action(); }
    catch (failure) { setError(message(failure, failureText)); }
    finally { setPending(false); }
  }

  function generate(event: FormEvent) {
    event.preventDefault();
    if (single && !window.confirm('Il compito ha una variante unica senza codice, già stampata: generando varianti con codice viene eliminata. Continuare?')) return;
    void run(async () => {
      const input = mode === 'personal' ? { examId: exam.id, personal: true } : { examId: exam.id, count: Number(count) };
      const data = await graphql<{ generateExamVariants: ExamMutation & { createdCount: number; warnings: string[] } }>(operations.generateExamVariants, { input });
      const result = requireSuccess(data.generateExamVariants);
      if (!result.exam) throw new Error('Compito non restituito dal server.');
      onChange(result.exam);
      setNotice([result.createdCount === 1 ? 'Generata 1 variante in bozza.' : `Generate ${result.createdCount} varianti in bozza.`, ...result.warnings]);
    }, 'Generazione non riuscita.');
  }

  async function print(format: 'pdf' | 'typst', onlyUnprinted = false) {
    setPrinting(format === 'typst' ? 'typst' : onlyUnprinted ? 'unprinted' : 'all'); setError(''); setNotice([]);
    try {
      const query = new URLSearchParams({ paper });
      if (booklet && paper === 'a3' && flipBack) query.set('flip_back', 'true');
      if (onlyUnprinted) query.set('unprinted', 'true');
      await downloadFile(`/exams/${encodeURIComponent(exam.id)}/${format}?${query}`, format === 'pdf' ? 'compito.pdf' : 'compito-typst.zip');
      // Il PDF registra le posizioni delle caselle e la data di stampa: si rilegge il compito.
      if (format === 'pdf') onChange(await reloadExam(exam.id));
    } catch (failure) { setError(message(failure, 'Stampa non riuscita.')); }
    finally { setPrinting(null); }
  }

  function remove(variants: ExamVariant[], text: string) {
    if (!window.confirm(text)) return;
    void run(async () => onChange(await mutateExam(operations.deleteExamVariants, { examId: exam.id, variantIds: variants.map(variant => variant.id) }, 'deleteExamVariants')),
      'Eliminazione non riuscita.');
  }

  function makeDefinitive() {
    void run(async () => {
      const data = await graphql<{ createVariantSubmissions: ExamMutation & { createdCount: number } }>(operations.createVariantSubmissions, { examId: exam.id });
      const result = requireSuccess(data.createVariantSubmissions);
      if (!result.exam) throw new Error('Compito non restituito dal server.');
      onChange(result.exam);
      setNotice([result.createdCount === 1 ? '1 variante è diventata definitiva.' : `${result.createdCount} varianti sono diventate definitive.`]);
    }, 'Operazione non riuscita.');
  }

  const busy = pending || printing !== null;
  const pdfCount = printing === 'unprinted' ? unprinted.length : coded.length;
  const state = (variant: ExamVariant) => variant.inUse ? 'definitiva'
    : variant.printedAt ? `bozza, stampata il ${formatDateTime(variant.printedAt)}` : 'bozza da stampare';
  return <section className="exam-section">
    <div className="section-heading"><h2>Varianti e stampa</h2>
      {printable && <div className="actions">
        {booklet && <select aria-label="Formato del PDF" value={paper} onChange={event => setPaper(event.target.value as Paper)}>
          <option value="a3">A3 già imposto (fronte 4|1, retro 2|3)</option>
          <option value="a4">Pagine A4 in ordine (libretto dalla stampante)</option>
        </select>}
        {booklet && paper === 'a3' && <label className="check" title="Ruota di 180° il retro dei fogli, per le stampanti che lo stampano capovolto">
          <input type="checkbox" checked={flipBack} onChange={event => { setFlipBack(event.target.checked); localStorage.setItem(FLIP_BACK_KEY, String(event.target.checked)); }} />Retro capovolto</label>}
        <button type="button" className="secondary" disabled={busy} title="Sorgente Typst del PDF in uno ZIP, da compilare con typst compile main.typ; non registra stampe" onClick={() => void print('typst')}>{printing === 'typst' && <Spinner />}Scarica Typst</button>
        {/* Con sole varianti da stampare il PDF di tutte coincide con quello delle varianti da stampare. */}
        {(coded.length === 0 || unprinted.length < coded.length) && <button type="button" disabled={busy} onClick={() => void print('pdf')}>{printing === 'all' ? <><Spinner />Preparazione PDF…</> : coded.length ? 'Scarica PDF di tutte le varianti' : open ? 'Scarica PDF senza codici' : 'Scarica PDF'}</button>}
      </div>}</div>
    {open && <p className="hint">I codici sono facoltativi: senza codici si stampa un solo foglio uguale per tutti, con la prima variante di ogni esercizio e nome e matricola da compilare (variante unica). {booklet ? `Il PDF A3 va stampato fronte-retro sul lato corto e piegato a metà.${exam.template === 'A3_TWO_PARTS' ? ' Contiene prima i libretti della prima parte e poi quelli della seconda, da consegnare separatamente.' : ''}` : exam.template === 'A4_LIST' ? 'Se le domande continuano sul retro, il PDF va stampato fronte-retro.' : exam.template === 'A4_TWO_PARTS' ? 'Il PDF va stampato fronte-retro: contiene prima i fogli della prima parte e poi quelli della seconda, da consegnare separatamente.' : 'Il PDF va stampato fronte-retro.'}</p>}
    {single && <p className="variant-summary">Variante unica senza codice{single.printedAt ? `, stampata il ${formatDateTime(single.printedAt)}` : ''}. I suoi elaborati si creano per studente, nell'elenco degli elaborati.</p>}
    {coded.length > 0 && <div className="variant-groups">
      <p>{definitive.length ? <><strong>{variantCount(definitive.length)} {definitive.length === 1 ? 'definitiva' : 'definitive'}</strong>: {definitive.length === 1 ? 'ha un elaborato e compare' : 'hanno un elaborato e compaiono'} nell'elenco degli elaborati.</>
        : 'Nessuna variante definitiva.'}</p>
      {printed.length > 0 && <div className="variant-group">
        <p><strong>{variantCount(printed.length)} in bozza, {printed.length === 1 ? 'stampata' : 'stampate'}</strong>: se hai distribuito i fogli rendile definitive, così compaiono nell'elenco degli elaborati e le scansioni si collegano; altrimenti eliminale.</p>
        <div className="actions">
          <button type="button" disabled={busy} onClick={makeDefinitive}>Rendi definitive le {variantCount(printed.length)} stampate</button>
          <button type="button" className="secondary danger" disabled={busy} onClick={() => remove(printed, `Eliminare le ${variantCount(printed.length)} in bozza già stampate? Se ne hai distribuito i fogli, rendile invece definitive.`)}>
            Elimina le {variantCount(printed.length)} stampate</button>
        </div></div>}
      {unprinted.length > 0 && <div className="variant-group">
        <p><strong>{variantCount(unprinted.length)} in bozza, da stampare</strong>: scarica il PDF per controllarle e stamparle; poi, distribuiti i fogli, potrai renderle definitive. Oppure eliminale.</p>
        <div className="actions">
          <button type="button" disabled={busy} onClick={() => void print('pdf', true)}>{printing === 'unprinted' ? <><Spinner />Preparazione PDF…</> : `Scarica il PDF delle ${variantCount(unprinted.length)} da stampare`}</button>
          <button type="button" className="secondary danger" disabled={busy} onClick={() => remove(unprinted, `Eliminare le ${variantCount(unprinted.length)} mai stampate? I loro codici potranno essere riassegnati.`)}>
            Elimina le {variantCount(unprinted.length)} da stampare</button>
        </div></div>}
      <p className="hint">Le varianti nascono in bozza. Il PDF fissa la posizione delle caselle, che la lettura ottica usa per leggere i fogli: una bozza si può ristampare, anche dopo aver cambiato il compito, oppure eliminare. Una variante definitiva non si elimina e si ristampa soltanto se le caselle restano nella stessa posizione.{' '}
        <button type="button" className="link-button" aria-expanded={showList} onClick={() => setShowList(value => !value)}>{showList ? 'Nascondi l\'elenco delle varianti' : 'Mostra l\'elenco delle varianti'}</button></p>
    </div>}
    {!exam.exercises.length ? <p className="muted-text">Aggiungi almeno un esercizio per generare le varianti.</p>
      : <form onSubmit={generate} className="generate-form">
        <fieldset disabled={busy}>
          <div className="generate-options">
            <label className="check"><input type="radio" name="mode" checked={mode === 'personal'} onChange={() => setMode('personal')} />
              Personalizzate, con i nomi degli studenti della prova{linked && ` «${linked.name}»`}{personalLabel}</label>
            <label className="check"><input type="radio" name="mode" checked={mode === 'anonymous'} onChange={() => setMode('anonymous')} />Anonime, in numero di</label>
            <input aria-label="Numero di varianti anonime" type="number" min={1} max={500} value={count} disabled={mode !== 'anonymous'} onChange={event => { countEdited.current = true; setCount(event.target.value); }} required />
          </div>
          <p className="hint">Ogni variante ha un codice, che determina l'ordine degli esercizi e delle risposte e la variante di ogni esercizio. Gli studenti che hanno già una variante personalizzata non ne ricevono un'altra; le nuove varianti prendono i codici liberi più bassi.</p>
          <div className="form-actions"><button disabled={mode === 'personal' && toGenerate === 0}>
            {mode === 'personal' && toGenerate ? `Genera ${variantCount(toGenerate)}` : mode === 'anonymous' && Number(count) > 0 ? `Genera ${variantCount(Number(count))}` : 'Genera varianti'}</button></div>
        </fieldset>
      </form>}
    {printing && <Waiting text={printing === 'typst' ? 'Preparazione del sorgente Typst…'
      : `Preparazione del PDF${pdfCount > 1 ? ` di ${variantCount(pdfCount)}` : ''}: la compilazione può richiedere qualche decina di secondi, il download parte da solo.`} />}
    {error && <p role="alert" className="error">{error}</p>}
    {notice.length > 0 && <ul role="status" className="generate-notice">{notice.map((line, index) => <li key={index}>{line}</li>)}</ul>}
    {showList && coded.length > 0 && <div className="table-scroll"><table className="sheet codes-table">
      <thead><tr><th>Codice</th><th>Studente previsto</th><th>Matricola</th><th>Chiave</th><th title="Esercizio nell'ordine di riferimento e variante, per ogni posizione del foglio">Composizione</th><th>Stato</th><th /></tr></thead>
      <tbody>{coded.map(variant => <tr key={variant.id}>
        <td className="code">{variant.code}</td>
        <td>{variant.personal ? [variant.lastName, variant.firstName].filter(Boolean).join(' ') || '—' : <span className="muted">anonima</span>}</td>
        <td>{variant.matricola ?? (variant.personal ? <span className="muted">mancante</span> : '')}</td>
        <td className="key">{variant.key}</td>
        <td className="composition">{compositionOf(exam, variant)}</td>
        <td>{state(variant)}</td>
        <td>{!variant.inUse && <button type="button" className="secondary small danger" disabled={busy}
          onClick={() => remove([variant], `Eliminare la variante ${variant.code} in bozza?`)}>Elimina</button>}</td>
      </tr>)}</tbody>
    </table></div>}
  </section>;
}

async function reloadExam(id: string) {
  return (await graphql<{ exam: Exam }>(operations.exam, { id })).exam;
}

type DownloadKind = 'qr' | 'solutions' | 'practice' | 'solutionsTypst' | 'practiceTypst';

/** Materiale per gli studenti: soluzioni e testo degli esercizi (PDF), per ogni compito con esercizi, e
 * link pubblico, senza login, con le risposte giuste di ogni codice compito. Il codice del link si crea una
 * volta e non cambia attivando o disattivando il link: il QR si stampa prima della prova. */
function StudentsSection({ exam, course, table, onChange }: { exam: Exam; course: Course | undefined; table: CourseTable | undefined; onChange: (exam: Exam) => void }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);
  const [downloading, setDownloading] = useState<'' | DownloadKind>('');
  const url = exam.answersToken ? `${window.location.origin}/r/${exam.answersToken}` : '';
  // Il link serve ai compiti con varianti con codice e risposta multipla; se esiste resta gestibile.
  const linkable = Boolean(exam.answersToken) || (exam.variants.some(variant => variant.code !== null) && exam.exercises.some(item => item.kind === 'CHOICE'));

  async function run(operation: string, field: string, variables: Record<string, unknown> = {}) {
    setPending(true); setError(''); setCopied(false);
    try { onChange(await mutateExam(operation, { examId: exam.id, ...variables }, field)); }
    catch (failure) { setError(message(failure, 'Operazione non riuscita.')); }
    finally { setPending(false); }
  }

  async function activate() {
    setPending(true); setError(''); setCopied(false);
    try {
      const saved = await publishExam(operations.setExamAnswersLink, 'setExamAnswersLink', { examId: exam.id, enabled: true });
      if (saved) onChange(saved);
    } catch (failure) { setError(message(failure, 'Operazione non riuscita.')); }
    finally { setPending(false); }
  }

  function remove() {
    if (!window.confirm('Eliminare il link? Il vecchio indirizzo e il QR già stampato non funzioneranno più; se ne potrà creare uno nuovo.')) return;
    void run(operations.deleteExamAnswersLink, 'deleteExamAnswersLink');
  }

  async function copy() {
    try { await navigator.clipboard.writeText(url); setCopied(true); }
    catch { setError('Copia non riuscita: selezionare il link a mano.'); }
  }

  async function download(kind: DownloadKind) {
    const paths = { qr: 'answers-qr', solutions: 'solutions', practice: 'solutions?practice=true', solutionsTypst: 'solutions/typst', practiceTypst: 'solutions/typst?practice=true' };
    const names = { qr: 'risposte-qr.pdf', solutions: 'soluzioni.pdf', practice: 'esercitazione.pdf', solutionsTypst: 'soluzioni-typst.zip', practiceTypst: 'esercitazione-typst.zip' };
    setPending(true); setDownloading(kind); setError('');
    try { await downloadFile(`/exams/${encodeURIComponent(exam.id)}/${paths[kind]}`, names[kind]); }
    catch (failure) { setError(message(failure, 'Scaricamento non riuscito.')); }
    finally { setPending(false); setDownloading(''); }
  }

  const waiting = { qr: 'Preparazione del foglio con il QR…', solutions: 'Preparazione delle soluzioni…', practice: 'Preparazione degli esercizi…',
    solutionsTypst: 'Preparazione del sorgente Typst…', practiceTypst: 'Preparazione del sorgente Typst…' };
  return <section className="exam-section">
    <div className="section-heading"><h2>Per gli studenti</h2></div>
    <div className="toolbar">
      <button type="button" className="secondary" disabled={pending} onClick={() => void download('solutions')}>{downloading === 'solutions' && <Spinner />}Soluzioni (PDF)</button>
      <button type="button" className="secondary" disabled={pending} onClick={() => void download('practice')}>{downloading === 'practice' && <Spinner />}Testo esercizi (PDF)</button>
      <button type="button" className="secondary" disabled={pending} title="Sorgente Typst delle soluzioni in uno ZIP, da compilare con typst compile main.typ" onClick={() => void download('solutionsTypst')}>{downloading === 'solutionsTypst' && <Spinner />}Soluzioni (Typst)</button>
      <button type="button" className="secondary" disabled={pending} title="Sorgente Typst del testo degli esercizi in uno ZIP, da compilare con typst compile main.typ" onClick={() => void download('practiceTypst')}>{downloading === 'practiceTypst' && <Spinner />}Testo esercizi (Typst)</button>
    </div>
    <p className="hint">Tutti gli esercizi del compito con tutte le varianti, senza codici né nomi degli studenti. Le soluzioni segnano la risposta giusta e riportano le soluzioni degli esercizi aperti, se inserite; il testo degli esercizi non ha né l\'una né le altre, e le risposte sono mescolate.</p>
    <ExamPublication exam={exam} course={course} table={table} onChange={onChange} />
    {linkable && <>
      <div className="section-heading subsection"><h3>Link alle risposte</h3>
        {!exam.answersToken
          ? <button type="button" disabled={pending} onClick={() => void run(operations.createExamAnswersLink, 'createExamAnswersLink')}>Crea link</button>
          : exam.answersEnabled
            ? <button type="button" className="secondary danger" disabled={pending} onClick={() => void run(operations.setExamAnswersLink, 'setExamAnswersLink', { enabled: false, confirm: false })}>Disattiva link</button>
            : <button type="button" disabled={pending} onClick={() => void activate()}>Attiva link</button>}</div>
      {exam.answersToken
        ? <><p className="answers-link"><a href={url} target="_blank" rel="noreferrer">{url}</a>
            <span className={exam.answersEnabled ? 'answers-state active' : 'answers-state'}>{exam.answersEnabled ? 'Attivo' : 'Non attivo'}</span>
            <button type="button" className="secondary" onClick={() => void copy()}>{copied ? 'Copiato' : 'Copia'}</button>
            <button type="button" className="secondary" disabled={pending} onClick={() => void download('qr')}>{downloading === 'qr' && <Spinner />}Scarica QR (PDF)</button>
            <button type="button" className="secondary danger" disabled={pending} onClick={remove}>Elimina link</button></p>
          <p className="hint">{exam.answersEnabled
            ? 'Chiunque abbia il link, anche senza login, inserendo un codice compito vede le lettere giuste nell\'ordine del foglio; non vede testi né nomi degli studenti. Il link resta attivo finché non lo disattivi.'
            : 'Il link non mostra ancora nulla: attivarlo a prova conclusa. Attivando e disattivando il link l\'indirizzo resta lo stesso, quindi il QR si può stampare subito.'}
            {' '}Il PDF contiene il QR e, più in piccolo, le risposte giuste di ogni codice compito: non mostrarlo prima della fine della prova.</p></>
        : <p className="hint">Il link permetterà a chi lo apre, anche senza login, di vedere le risposte giuste di un codice compito. Si crea disattivato: si può stampare subito il QR e attivare il link a prova conclusa.</p>}
    </>}
    {downloading && <Waiting text={waiting[downloading]} />}
    {error && <p role="alert" className="error">{error}</p>}
  </section>;
}

/** Invia il PDF scansionato; l'elaborazione prosegue in background sul server. */
async function uploadScan(exam: Exam, file: File): Promise<string> {
  let response: Response;
  try {
    response = await fetch(`/exams/${encodeURIComponent(exam.id)}/scans`, {
      method: 'POST', body: file,
      headers: { 'X-Gradient-Request': '1', 'Content-Type': 'application/pdf', 'X-Filename': encodeURIComponent(file.name) },
    });
  } catch {
    throw new Error('Backend non raggiungibile. Verifica che sia avviato.');
  }
  if (response.status === 401) {
    window.dispatchEvent(new Event('gradient-session-expired'));
    throw new Error('Sessione scaduta. Accedi nuovamente.');
  }
  const body = await response.json().catch(() => null) as { id?: string; detail?: string } | null;
  if (!response.ok || !body?.id) throw new Error(body?.detail ?? `Il backend ha risposto con errore HTTP ${response.status}.`);
  return body.id;
}

export function scanStatusText(scan: ExamScan) {
  switch (scan.status) {
    case 'queued': return 'In coda';
    case 'running': return `Lettura in corso: ${scan.pagesDone}${scan.pagesTotal ? `/${scan.pagesTotal}` : ''} pagine`;
    case 'failed': return `Non riuscita: ${scan.error ?? 'errore'}`;
    case 'interrupted': return scan.error ?? 'Interrotta';
    default: return [`${scan.sheetCount} fogli`, scan.reviewCount && `${scan.reviewCount} da rivedere`, scan.errorCount && `${scan.errorCount} illeggibili`].filter(Boolean).join(' · ');
  }
}

/** live: la pagina riceve gli avvisi in tempo reale e version cambia a ogni avviso; senza, durante la
 *  lettura l'elenco si rilegge da solo e lo segnala alla pagina con onUpdate. */
function ScansSection({ exam, courseId, live, version, onUpdate }: { exam: Exam; courseId: string; live: boolean; version: number; onUpdate: () => void }) {
  const [scans, setScans] = useState<ExamScan[] | null>(null);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState('');
  const [uploading, setUploading] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const active = scans?.some(scan => scan.status === 'queued' || scan.status === 'running') ?? false;
  // Durante la lettura e alla sua fine gli elaborati e i fogli cambiano: lo si segnala alla pagina.
  const wasActive = useRef(false);
  useEffect(() => {
    if (!live && (active || wasActive.current)) onUpdate();
    wasActive.current = active;
  }, [scans, active, live, onUpdate]);

  useEffect(() => {
    let current = true;
    graphql<{ examScans: ExamScan[] }>(operations.examScans, { examId: exam.id }).then(
      data => { if (current) { setScans(data.examScans); setError(''); } },
      failure => { if (current) setError(message(failure, 'Caricamento non riuscito.')); },
    );
    return () => { current = false; };
  }, [exam.id, revision, version]);

  // Durante l'elaborazione, senza avvisi in tempo reale, l'elenco si aggiorna da solo.
  useEffect(() => {
    if (!active || live) return;
    const timer = setTimeout(() => setRevision(value => value + 1), 1500);
    return () => clearTimeout(timer);
  }, [active, live, scans]);

  async function upload(file: File) {
    setUploading(true); setError('');
    try { await uploadScan(exam, file); setRevision(value => value + 1); }
    catch (failure) { setError(message(failure, 'Caricamento non riuscito.')); }
    finally { setUploading(false); if (input.current) input.current.value = ''; }
  }

  return <section className="exam-section">
    <div className="section-heading"><h2>Lettura ottica</h2>
      <button type="button" disabled={uploading || !exam.variants.some(variant => variant.code !== null && variant.printedAt)} onClick={() => input.current?.click()}>{uploading ? 'Caricamento…' : 'Carica scansione (PDF)'}</button>
      <input ref={input} type="file" accept="application/pdf,.pdf" hidden onChange={event => { const file = event.target.files?.[0]; if (file) void upload(file); }} />
    </div>
    <p className="hint">Scansione dei fogli compilati in un unico PDF, a 300 dpi in scala di grigi, con il foglio intero. Per ogni variante si usano le posizioni delle caselle della sua ultima stampa. Ogni foglio letto alimenta l'elaborato senza dati del suo codice; i fogli di codici già elaborati, di varianti in bozza o sconosciuti restano da rivedere.</p>
    {error && <p role="alert" className="error">{error}</p>}
    {scans === null ? <p role="status">Caricamento…</p> : !scans.length
      ? <p className="muted-text">Nessuna scansione caricata.</p>
      : <ul className="link-list">{scans.map(scan => <li key={scan.id}><a href={scanHref(courseId, exam.id, scan.id)}>
          <strong>{scan.filename}</strong><span>{formatDateTime(scan.createdAt)} · {scanStatusText(scan)}</span><span aria-hidden="true">›</span></a></li>)}</ul>}
  </section>;
}

export default function ExamPage({ courseId, examId }: { courseId: string; examId: string }) {
  const [revision, setRevision] = useState(0);
  const courses = useList<Course>(operations.courses, 'courses', null, revision);
  const tables = useList<CourseTable>(operations.tables, 'courseTables', courseId, revision);
  const [exam, setExam] = useState<Exam | null>(null);
  const [loadError, setLoadError] = useState('');
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState('');
  // Cambia durante e dopo la lettura di una scansione: l'elenco degli elaborati ricarica i fogli.
  const [scansVersion, setScansVersion] = useState(0);

  async function refresh() {
    try { setExam(await reloadExam(examId)); }
    catch (failure) { setError(message(failure, 'Aggiornamento del compito non riuscito.')); }
  }
  const onScansUpdate = useCallback(() => {
    setScansVersion(value => value + 1);
    reloadExam(examId).then(setExam, () => undefined);
  }, [examId]);
  // Modifiche di colleghi e avanzamento delle scansioni: si rileggono compito, fogli e scansioni.
  const onLive = useCallback(() => {
    setScansVersion(value => value + 1);
    stableRead(() => reloadExam(examId)).then(fresh => { if (fresh) setExam(fresh); }, () => undefined);
  }, [examId]);
  const live = useLiveUpdates(exam ? `/events/exams/${examId}` : null, onLive);

  useEffect(() => {
    let active = true;
    setLoadError(''); setNotFound(false);
    graphql<{ exam: Exam }>(operations.exam, { id: examId }).then(
      data => { if (active) setExam(data.exam); },
      failure => { if (!active) return; const text = message(failure, 'Caricamento non riuscito.'); if (/non trovato/i.test(text)) setNotFound(true); else setLoadError(text); },
    );
    return () => { active = false; };
  }, [examId, revision]);

  async function remove() {
    if (!exam || !window.confirm(`Eliminare il compito «${exam.title}» con le sue varianti e i suoi ${exam.submissions.length} elaborati? Gli esercizi dell'archivio non vengono modificati.`)) return;
    setError('');
    try {
      requireSuccess((await graphql<{ deleteExam: MutationResult<object> }>(operations.deleteExam, { id: exam.id })).deleteExam);
      window.location.hash = courseHref(courseId);
    } catch (failure) { setError(message(failure, 'Eliminazione non riuscita.')); }
  }

  const course = courses.items.find(item => item.id === courseId);
  const table = tables.items.find(item => item.id === exam?.tableId);
  useBreadcrumbs([{ ...courseCrumb(course), href: courseHref(courseId) },
    { label: table?.name ?? LOADING, href: table && tableHref(courseId, table.id) }, exam ? { label: exam.title, detail: [TEMPLATE_NAMES[exam.template],
    exam.date && formatDate(exam.date), `${exam.exercises.length} esercizi`, variantsText(exam.variants.length),
    exam.submissions.length === 1 ? '1 elaborato' : `${exam.submissions.length} elaborati`].filter(Boolean).join(' · ') } : { label: LOADING }]);
  if (notFound || (exam && exam.courseId !== courseId)) return <NotFound text="Compito non trovato." />;
  if (loadError || courses.error || tables.error) return <LoadError text={loadError || courses.error || tables.error} onRetry={() => setRevision(value => value + 1)} />;
  if (!exam || courses.loading || tables.loading) return <p role="status">Caricamento…</p>;

  return <>
    <div className="page-heading"><div />
      <button type="button" className="secondary danger" onClick={() => void remove()}>Elimina compito</button></div>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="exam-layout">
      <SettingsForm key={exam.id} exam={exam} tables={tables.items} onSaved={setExam} />
      <ExercisesSection exam={exam} onChange={setExam} />
      <section className="exam-section"><SubmissionList exam={exam} courseId={courseId} version={scansVersion} onChange={setExam} onReload={() => void refresh()} /></section>
      {exam.exercises.length > 0 && <StudentsSection exam={exam} course={course} table={table} onChange={setExam} />}
      <VariantsSection exam={exam} tables={tables.items} onChange={setExam} />
      {exam.template === 'A4' && <ScansSection exam={exam} courseId={courseId} live={live} version={scansVersion} onUpdate={onScansUpdate} />}
    </div>
  </>;
}
