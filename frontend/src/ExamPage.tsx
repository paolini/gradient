import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, operations, requireSuccess } from './api';
import type { Course, CourseTable, Exam, ExamExercise, ExamSubmission, ExamVariant, ExamScan, ExamTemplate, ExerciseKind, ExerciseRevision, ExerciseSummary, ExerciseVariant, MutationResult } from './api';
import Dialog from './Dialog';
import { KIND_NAMES, KindSelect, OpenVariantEditor, Preview, RevisionList, VariantEditor, emptyVariant, exerciseHref, exercisesHref, withoutErrors } from './Exercises';
import { LoadError, NotFound, courseDetails, courseHref, formatDate, formatDateTime, message, scanHref, useList, Required, RequiredLegend } from './common';
import RecordPanel from './RecordPanel';

type ExamMutation = MutationResult<{ exam: Exam | null }>;

const variantsLabel = (count: number) => count === 1 ? '1 variante' : `${count} varianti`;
const pointsLabel = (points: string) => points === '1' ? '1 punto' : `${points} punti`;
const TEMPLATE_NAMES: Record<ExamTemplate, string> = { A4: 'A4 risposta multipla', A3: 'A3 due esercizi aperti' };
type Paper = 'a3' | 'a4';
const FLIP_BACK_KEY = 'gradient.flipBack';

/** Esegue una mutation che restituisce il compito aggiornato. */
async function mutateExam(operation: string, variables: Record<string, unknown>, field: string): Promise<Exam> {
  const data = await graphql<Record<string, ExamMutation>>(operation, variables);
  const result = requireSuccess(data[field]);
  if (!result.exam) throw new Error('Compito non restituito dal server.');
  return result.exam;
}

function SettingsForm({ exam, tables, onSaved }: { exam: Exam; tables: CourseTable[]; onSaved: (exam: Exam) => void }) {
  const [title, setTitle] = useState(exam.title);
  const [correct, setCorrect] = useState(exam.pointsCorrect);
  const [wrong, setWrong] = useState(exam.pointsWrong);
  const [blank, setBlank] = useState(exam.pointsBlank);
  const [header, setHeader] = useState(exam.header);
  const [date, setDate] = useState(exam.date ?? '');
  const [duration, setDuration] = useState(exam.durationMinutes?.toString() ?? '');
  const [complement, setComplement] = useState(exam.complementCorrection);
  const [template, setTemplate] = useState<ExamTemplate>(exam.template);
  const [tableId, setTableId] = useState(exam.tableId ?? '');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const dirty = title !== exam.title || correct !== exam.pointsCorrect || wrong !== exam.pointsWrong || blank !== exam.pointsBlank || header !== exam.header || date !== (exam.date ?? '') || duration !== (exam.durationMinutes?.toString() ?? '') || complement !== exam.complementCorrection || template !== exam.template || tableId !== (exam.tableId ?? '');

  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true); setError(''); setNotice('');
    try {
      const saved = await mutateExam(operations.updateExam, { input: { id: exam.id, title, pointsCorrect: correct, pointsWrong: wrong, pointsBlank: blank, header, date: date || null, durationMinutes: duration ? Number(duration) : null, complementCorrection: complement, template, tableId: tableId || null } }, 'updateExam');
      // Il server normalizza i numeri (per esempio 0.50 diventa 0,5).
      setTitle(saved.title); setCorrect(saved.pointsCorrect); setWrong(saved.pointsWrong); setBlank(saved.pointsBlank); setHeader(saved.header); setDate(saved.date ?? ''); setDuration(saved.durationMinutes?.toString() ?? ''); setComplement(saved.complementCorrection); setTemplate(saved.template); setTableId(saved.tableId ?? '');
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
          <label>Data<input type="date" value={date} onChange={event => setDate(event.target.value)} min="1000-01-01" max="9999-12-31" /></label>
          <label>Tempo a disposizione, in minuti<input type="number" value={duration} onChange={event => setDuration(event.target.value)} min={1} max={1440} step={1} /></label>
        </div>
        <label className="template-field">Tabella della prova<select value={tableId} onChange={event => setTableId(event.target.value)}>
          <option value="">Nessuna</option>
          {tables.map(table => <option key={table.id} value={table.id}>{table.name}{table.date ? ` (${formatDate(table.date)})` : ''}</option>)}
        </select></label>
        <p className="hint">Gli studenti della tabella ricevono le varianti personali e sono i candidati per i fogli delle varianti anonime: se il riconoscimento della scrittura è attivo, le scansioni abbinano ogni foglio allo studente che vi ha scritto cognome, nome e matricola. Nella tabella si registrano i risultati degli elaborati.</p>
        {tableId !== (exam.tableId ?? '') && exam.variants.some(variant => variant.personal) && <p className="hint warning" role="status">Le varianti personali già generate restano assegnate agli studenti della tabella precedente: le nuove varianti personali saranno per gli studenti della tabella scelta che non ne hanno una.</p>}
        <label className="template-field">Modello di stampa<select value={template} onChange={event => setTemplate(event.target.value as ExamTemplate)}>
          <option value="A4">{TEMPLATE_NAMES.A4}: un foglio solo fronte per variante, con lettura ottica</option>
          <option value="A3">{TEMPLATE_NAMES.A3}: un A3 fronte-retro piegato a libretto</option>
        </select></label>
        {template === 'A3' && <p className="hint">Pagina 1: intestazione e spazio per l'esercizio 2; pagina 2: esercizio 1, che prosegue nella 3; pagina 4: esercizio 2. Servono esattamente due esercizi a risposta aperta.</p>}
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
        <p className="hint">{template === 'A3'
          ? 'Testo Typst stampato in testa alla pagina 1, per esempio brevi istruzioni. Corso, data, titolo, nome, matricola, codice e tempo sono già inclusi.'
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
  const [kind, setKind] = useState<ExerciseKind | ''>(exam.template === 'A3' ? 'OPEN' : '');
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

function VersionsDialog({ item, locked, generated, onChange, onClose }: { item: ExamExercise; locked: boolean; generated: boolean; onChange: (exam: Exam) => void; onClose: () => void }) {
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
    if (locked && !window.confirm(LOCKED_CONFIRM)) return;
    if (generated && !window.confirm(RELEASE_CONFIRM)) return;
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
    + 'tutte inutilizzate: andranno generate di nuovo e i fogli già stampati non saranno più validi. Continuare?');
}

const RELEASE_CONFIRM = 'Il compito ha varianti inutilizzate: se cambiano il tipo, il numero di varianti o il numero di risposte, vengono eliminate '
  + 'e andranno generate di nuovo. Continuare?';

/** Avviso per le modifiche agli esercizi di un compito con varianti in uso. */
function LockedWarning() {
  return <div role="note" className="locked-note">
    <p><strong>Il compito ha varianti in uso, cioè con elaborati.</strong> Si possono cambiare testi, risposte, risposta giusta e soluzioni,
      ma non il tipo, il numero di varianti o il numero di risposte: le varianti conservano variante dell'esercizio e ordine delle risposte.</p>
    <p>Chiave, punteggi delle scansioni e risposte del link pubblico seguono la nuova versione. I fogli già stampati o consegnati,
      compreso quello con il codice QR, restano come sono: ristampando, i fogli nuovi saranno diversi.</p>
  </div>;
}

function ReviseDialog({ item, locked, generated, onChange, onClose }: { item: ExamExercise; locked: boolean; generated: boolean; onChange: (exam: Exam) => void; onClose: () => void }) {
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
    if (locked && !window.confirm(LOCKED_CONFIRM)) return;
    if (generated && !window.confirm(RELEASE_CONFIRM)) return;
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
        {variants.map((variant, index) => <Editor key={index} variant={variant} index={index} count={variants.length} errors={errors} locked={locked}
          onChange={next => change(variants.map((entry, current) => current === index ? next : entry), `variants.${index}`)}
          onDuplicate={() => change([...variants.slice(0, index + 1), { ...variant, options: [...variant.options] }, ...variants.slice(index + 1)])}
          onRemove={() => change(variants.filter((_, current) => current !== index))} />)}
        {!locked && <button type="button" className="secondary" onClick={() => change([...variants, emptyVariant(kind)])}>+ Variante</button>}
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>Salva per questo compito</button></div>
      </fieldset>
    </form>
  </Dialog>;
}

function ExerciseItem({ item, courseId, index, count, locked, generated, busy, onAction, onExam }: {
  item: ExamExercise; courseId: string; index: number; count: number; locked: boolean; generated: boolean; busy: boolean;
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
    {dialog === 'versions' && <VersionsDialog item={item} locked={locked} generated={generated} onChange={onExam} onClose={() => setDialog('')} />}
    {dialog === 'revise' && <ReviseDialog item={item} locked={locked} generated={generated} onChange={onExam} onClose={() => setDialog('')} />}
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
    {locked && <p className="locked-note">Il compito ha varianti in uso, cioè con elaborati: gli esercizi non si aggiungono, tolgono o riordinano. Con «Ritocca» e «Versioni» si possono ancora correggere testi e risposte.</p>}
    {generated && <p className="hint">Il compito ha varianti generate ma inutilizzate: aggiungendo, togliendo o riordinando gli esercizi vengono eliminate.</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {!exam.exercises.length
      ? <p className="muted-text">Nessun esercizio. Aggiungili dall'archivio: il compito usa la versione attuale di ciascuno, che non cambia se poi modifichi l'archivio.</p>
      : <>
        <ol className="exam-exercises">{exam.exercises.map((item, index) => <ExerciseItem key={item.id} item={item} courseId={exam.courseId} index={index} count={exam.exercises.length}
          locked={locked} generated={generated} busy={busy} onAction={action => void act(item, index, action)} onExam={onChange} />)}</ol>
        <p className="hint">Nei fogli l'ordine degli esercizi a risposta multipla e delle loro risposte viene permutato per ogni variante; gli esercizi a risposta aperta seguono in quest'ordine, che è quello di riferimento.</p>
      </>}
    {adding && <AddExercisesDialog exam={exam} onAdded={onChange} onClose={() => setAdding(false)} />}
  </section>;
}

/** Scarica un file generato dal backend con il nome indicato nella risposta. */
async function downloadFile(path: string, fallbackName: string) {
  let response: Response;
  try {
    response = await fetch(path, { headers: { 'X-Gradient-Request': '1' } });
  } catch {
    throw new Error('Backend non raggiungibile. Verifica che sia avviato.');
  }
  if (response.status === 401) {
    window.dispatchEvent(new Event('gradient-session-expired'));
    throw new Error('Sessione scaduta. Accedi nuovamente.');
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(body?.detail ?? `Il backend ha risposto con errore HTTP ${response.status}.`);
  }
  const disposition = response.headers.get('Content-Disposition') ?? '';
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url; link.download = name;
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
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

function VariantsSection({ exam, tables, onChange }: { exam: Exam; tables: CourseTable[]; onChange: (exam: Exam) => void }) {
  const linked = tables.find(table => table.id === exam.tableId) ?? null;
  const [mode, setMode] = useState<'personal' | 'anonymous'>(exam.tableId ? 'personal' : 'anonymous');
  const [count, setCount] = useState('30');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState<string[]>([]);
  const [printing, setPrinting] = useState(false);
  const [paper, setPaper] = useState<Paper>('a3');
  const [final, setFinal] = useState(false);
  const [onlyUnused, setOnlyUnused] = useState(false);
  const [showList, setShowList] = useState(false);
  // Retro capovolto: dipende dalla stampante, quindi il browser ricorda la scelta per tutti i compiti.
  const [flipBack, setFlipBack] = useState(() => localStorage.getItem(FLIP_BACK_KEY) === 'true');
  const open = exam.template === 'A3';
  const coded = exam.variants.filter(variant => variant.code !== null);
  const unused = exam.variants.filter(variant => !variant.inUse);
  const single = exam.variants.length === 1 && coded.length === 0 ? exam.variants[0] : null;
  const printable = coded.length > 0 || (open && exam.exercises.length > 0);
  const toDistribute = coded.filter(variant => variant.printedAt && !variant.inUse).length;

  useEffect(() => { if (!exam.tableId) setMode('anonymous'); }, [exam.tableId]);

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
      setNotice([result.createdCount === 1 ? 'Generata 1 variante.' : `Generate ${result.createdCount} varianti.`, ...result.warnings]);
    }, 'Generazione non riuscita.');
  }

  async function print(format: 'pdf' | 'typst') {
    setPrinting(true); setError(''); setNotice([]);
    try {
      const query = new URLSearchParams({ paper });
      if (open && paper === 'a3' && flipBack) query.set('flip_back', 'true');
      if (onlyUnused) query.set('unused', 'true');
      if (format === 'pdf' && final) query.set('final', 'true');
      await downloadFile(`/exams/${encodeURIComponent(exam.id)}/${format}?${query}`, format === 'pdf' ? 'compito.pdf' : 'compito-typst.zip');
      // La stampa registra coordinate, data ed eventualmente gli elaborati: si rilegge il compito.
      if (format === 'pdf') onChange(await reloadExam(exam.id));
      if (format === 'pdf' && final) setFinal(false);
    } catch (failure) { setError(message(failure, 'Stampa non riuscita.')); }
    finally { setPrinting(false); }
  }

  function removeUnused() {
    if (!window.confirm(`Eliminare le ${unused.length} varianti inutilizzate? Non hanno elaborati; i loro codici potranno essere riassegnati. Se ne hai già distribuito i fogli, crea prima gli elaborati.`)) return;
    void run(async () => onChange(await mutateExam(operations.deleteExamVariants, { examId: exam.id, variantIds: null }, 'deleteExamVariants')), 'Eliminazione non riuscita.');
  }

  function removeOne(variant: ExamVariant) {
    if (!window.confirm(`Eliminare la variante ${variant.code ?? 'senza codice'}?`)) return;
    void run(async () => onChange(await mutateExam(operations.deleteExamVariants, { examId: exam.id, variantIds: [variant.id] }, 'deleteExamVariants')), 'Eliminazione non riuscita.');
  }

  function createSubmissions() {
    void run(async () => {
      const data = await graphql<{ createVariantSubmissions: ExamMutation & { createdCount: number } }>(operations.createVariantSubmissions, { examId: exam.id });
      const result = requireSuccess(data.createVariantSubmissions);
      if (!result.exam) throw new Error('Compito non restituito dal server.');
      onChange(result.exam);
      setNotice([result.createdCount === 1 ? 'Creato 1 elaborato.' : `Creati ${result.createdCount} elaborati.`]);
    }, 'Creazione non riuscita.');
  }

  const busy = pending || printing;
  return <section className="exam-section">
    <div className="section-heading"><h2>Varianti e stampa</h2>
      {printable && <div className="actions">
        {open && <select aria-label="Formato del PDF" value={paper} onChange={event => setPaper(event.target.value as Paper)}>
          <option value="a3">A3 già imposto (fronte 4|1, retro 2|3)</option>
          <option value="a4">Pagine A4 in ordine (libretto dalla stampante)</option>
        </select>}
        {open && paper === 'a3' && <label className="check" title="Ruota di 180° il retro dei fogli, per le stampanti che lo stampano capovolto">
          <input type="checkbox" checked={flipBack} onChange={event => { setFlipBack(event.target.checked); localStorage.setItem(FLIP_BACK_KEY, String(event.target.checked)); }} />Retro capovolto</label>}
        {coded.length > 0 && unused.length > 0 && unused.length < exam.variants.length && <label className="check" title="Stampa soltanto le varianti senza elaborati">
          <input type="checkbox" checked={onlyUnused} onChange={event => setOnlyUnused(event.target.checked)} />Solo inutilizzate</label>}
        {coded.length > 0 && <label className="check" title="Da scegliere quando si stampano i fogli da distribuire: ogni variante stampata riceve un elaborato senza dati">
          <input type="checkbox" checked={final} onChange={event => setFinal(event.target.checked)} />Stampa finale</label>}
        <button type="button" className="secondary" disabled={busy} title="Sorgente Typst del PDF in uno ZIP, da compilare con typst compile main.typ" onClick={() => void print('typst')}>Scarica Typst</button>
        <button type="button" disabled={busy} onClick={() => void print('pdf')}>{printing ? 'Preparazione PDF…' : coded.length || !open ? 'Scarica PDF' : 'Scarica PDF senza codici'}</button>
      </div>}</div>
    {open && <p className="hint">I codici sono facoltativi: senza codici si stampa un solo foglio uguale per tutti, con la prima variante di ogni esercizio e nome e matricola da compilare (variante unica). Il PDF A3 va stampato fronte-retro sul lato corto e piegato a metà.</p>}
    {coded.length > 0 && <p className="hint">Con «Stampa finale» ogni variante stampata riceve un elaborato senza dati, in attesa della consegna: sceglila quando stampi i fogli da distribuire, non per le prove di stampa. Una variante con elaborati è in uso: non si elimina e si ristampa soltanto se le caselle restano nella stessa posizione.</p>}
    {exam.variants.length > 0 && <p className="variant-summary">
      {single ? <>Variante unica senza codice{single.printedAt ? `, stampata il ${formatDateTime(single.printedAt)}` : ''}{single.inUse ? ', in uso' : ''}.</>
        : <>{variantsText(exam.variants.length)}, di cui {unused.length === 1 ? '1 inutilizzata' : `${unused.length} inutilizzate`}.</>}
      {' '}<button type="button" className="link-button" aria-expanded={showList} onClick={() => setShowList(value => !value)}>{showList ? 'Nascondi l\'elenco' : 'Mostra l\'elenco'}</button>
      {unused.length > 0 && <> · <button type="button" className="link-button" disabled={busy} onClick={removeUnused}>Elimina le inutilizzate</button></>}
      {toDistribute > 0 && <> · <button type="button" className="link-button" disabled={busy} title="Per i fogli distribuiti senza aver scelto la stampa finale" onClick={createSubmissions}>
        Crea gli elaborati delle {toDistribute === 1 ? 'variante stampata inutilizzata' : `${toDistribute} varianti stampate inutilizzate`}</button></>}
    </p>}
    {!exam.exercises.length ? <p className="muted-text">Aggiungi almeno un esercizio per generare le varianti.</p>
      : <form onSubmit={generate} className="generate-form">
        <fieldset disabled={busy}>
          <div className="generate-options">
            <label className="check"><input type="radio" name="mode" checked={mode === 'personal'} disabled={!exam.tableId} onChange={() => setMode('personal')} />
              {exam.tableId ? <>Personali, per gli studenti della tabella «{linked?.name ?? 'collegata'}»</> : 'Personali, per gli studenti della tabella'}</label>
            <label className="check"><input type="radio" name="mode" checked={mode === 'anonymous'} onChange={() => setMode('anonymous')} />Anonime, in numero di</label>
            <input aria-label="Numero di varianti anonime" type="number" min={1} max={500} value={count} disabled={mode !== 'anonymous'} onChange={event => setCount(event.target.value)} required />
          </div>
          {!exam.tableId && <p className="hint">Per le varianti personali collegare una tabella al compito nelle impostazioni («Tabella della prova»).</p>}
          <p className="hint">Ogni variante ha un codice, che determina l'ordine degli esercizi e delle risposte e la variante di ogni esercizio. Gli studenti che hanno già una variante personale non ne ricevono un'altra; le nuove varianti prendono i codici liberi più bassi.</p>
          <div className="form-actions"><button>Genera varianti</button></div>
        </fieldset>
      </form>}
    {error && <p role="alert" className="error">{error}</p>}
    {notice.length > 0 && <ul role="status" className="generate-notice">{notice.map((line, index) => <li key={index}>{line}</li>)}</ul>}
    {showList && exam.variants.length > 0 && <div className="table-scroll"><table className="sheet codes-table">
      <thead><tr><th>Codice</th><th>Studente previsto</th><th>Matricola</th><th>Chiave</th><th title="Esercizio nell'ordine di riferimento e variante, per ogni posizione del foglio">Composizione</th><th>Stato</th><th /></tr></thead>
      <tbody>{exam.variants.map(variant => <tr key={variant.id}>
        <td className="code">{variant.code ?? '—'}</td>
        <td>{variant.personal ? [variant.lastName, variant.firstName].filter(Boolean).join(' ') || '—' : <span className="muted">anonima</span>}</td>
        <td>{variant.matricola ?? (variant.personal ? <span className="muted">mancante</span> : '')}</td>
        <td className="key">{variant.key}</td>
        <td className="composition">{compositionOf(exam, variant)}</td>
        <td>{variant.inUse ? 'in uso' : 'inutilizzata'}{variant.printedAt ? <small className="muted"> · stampata il {formatDateTime(variant.printedAt)}</small> : null}</td>
        <td>{!variant.inUse && <button type="button" className="secondary small danger" disabled={busy} onClick={() => removeOne(variant)}>Elimina</button>}</td>
      </tr>)}</tbody>
    </table></div>}
  </section>;
}

async function reloadExam(id: string) {
  return (await graphql<{ exam: Exam }>(operations.exam, { id })).exam;
}

type ExamStudent = { id: string; matricola: string | null; lastName: string; firstName: string };

/** Studente dell'elaborato da mostrare: nuovo, dalla tabella (con i dati da aggiornare) o previsto dalla variante personale. */
function submissionStudent(submission: ExamSubmission, variant: ExamVariant | undefined): { name: string; matricola: string } {
  if (submission.studentMatch === 'new' && submission.newStudent) {
    return { name: `${submission.newStudent.lastName} ${submission.newStudent.firstName}`.trim(), matricola: submission.newStudent.matricola ?? '' };
  }
  const data = submission.studentUpdate ?? submission.student;
  if (data) return { name: `${data.lastName} ${data.firstName}`.trim(), matricola: data.matricola ?? '' };
  if (submission.personal && variant) return { name: [variant.lastName, variant.firstName].filter(Boolean).join(' '), matricola: variant.matricola ?? '' };
  return { name: '', matricola: '' };
}

const NEW_STUDENT = '__new__';
const EXPECTED = '__expected__';

/** Inserimento a mano di studente, risposte e punti di un elaborato. */
function SubmissionDialog({ exam, submission, variant, onChange, onClose }: {
  exam: Exam; submission: ExamSubmission; variant: ExamVariant | undefined; onChange: (exam: Exam) => void; onClose: () => void;
}) {
  const openItems = exam.exercises.filter(item => item.kind === 'OPEN');
  const savedStudent = submission.studentMatch === 'new' ? NEW_STUDENT
    : submission.studentMatch === 'personal' ? EXPECTED : submission.student?.rowId ?? '';
  const [students, setStudents] = useState<ExamStudent[] | null>(exam.tableId ? null : []);
  const [student, setStudent] = useState(savedStudent);
  const [newStudent, setNewStudent] = useState({
    matricola: submission.newStudent?.matricola ?? '', lastName: submission.newStudent?.lastName ?? '', firstName: submission.newStudent?.firstName ?? '' });
  const [answers, setAnswers] = useState(submission.answers ?? '');
  const [points, setPoints] = useState<Record<string, string>>(Object.fromEntries(submission.points.map(item => [item.exerciseId, item.value])));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!exam.tableId) return;
    let active = true;
    graphql<{ studentRows: ExamStudent[] }>(operations.scanStudents, { tableId: exam.tableId }).then(
      data => { if (active) setStudents([...data.studentRows].sort((a, b) => `${a.lastName} ${a.firstName}`.localeCompare(`${b.lastName} ${b.firstName}`, 'it'))); },
      failure => { if (active) setError(message(failure, 'Caricamento degli studenti non riuscito.')); });
    return () => { active = false; };
  }, [exam.tableId]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const input: Record<string, unknown> = { id: submission.id };
    const newChanged = student === NEW_STUDENT && (submission.studentMatch !== 'new' || newStudent.lastName !== (submission.newStudent?.lastName ?? '')
      || newStudent.firstName !== (submission.newStudent?.firstName ?? '') || newStudent.matricola !== (submission.newStudent?.matricola ?? ''));
    if (student !== savedStudent || newChanged) {
      input.student = student === EXPECTED ? { automatic: true }
        : student === NEW_STUDENT ? { new: true, newStudent: { ...newStudent, matricola: newStudent.matricola.trim() || null } }
        : { rowId: student || null };
    }
    if (submission.key && answers !== (submission.answers ?? '')) input.answers = answers.trim() ? answers : null;
    const saved = Object.fromEntries(submission.points.map(item => [item.exerciseId, item.value]));
    const changed = openItems.filter(item => (points[item.id] ?? '').trim() !== (saved[item.id] ?? ''));
    if (changed.length) input.points = changed.map(item => ({ exerciseId: item.id, value: (points[item.id] ?? '').trim() }));
    if (Object.keys(input).length === 1) { onClose(); return; }
    setPending(true); setError('');
    try {
      onChange(await mutateExam(operations.updateExamSubmission, { input }, 'updateExamSubmission'));
      onClose();
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); setPending(false); }
  }

  const expected = variant?.personal ? [variant.lastName, variant.firstName].filter(Boolean).join(' ') : '';
  return <Dialog title={submission.code !== null ? `Elaborato del codice ${submission.code}` : 'Elaborato'} wide onClose={() => { if (!pending) onClose(); }}>
    <form onSubmit={submit} className="submission-form">
      <fieldset disabled={pending}>
        <label>Studente<select value={student} onChange={event => setStudent(event.target.value)} disabled={students === null}>
          {variant?.personal && <option value={EXPECTED}>Previsto: {expected || 'studente della variante'}</option>}
          <option value="">{students === null ? 'Caricamento…' : 'Nessuno, da identificare'}</option>
          {(students ?? []).map(item => <option key={item.id} value={item.id}>{item.lastName} {item.firstName}{item.matricola ? ` (${item.matricola})` : ''}</option>)}
          <option value={NEW_STUDENT}>Nuovo studente, assente dalla tabella</option>
        </select></label>
        {student === NEW_STUDENT && <div className="title-row">
          <label>Cognome<input value={newStudent.lastName} onChange={event => setNewStudent({ ...newStudent, lastName: event.target.value })} required maxLength={200} /></label>
          <label>Nome<input value={newStudent.firstName} onChange={event => setNewStudent({ ...newStudent, firstName: event.target.value })} required maxLength={200} /></label>
          <label>Matricola<input value={newStudent.matricola} onChange={event => setNewStudent({ ...newStudent, matricola: event.target.value })} maxLength={64} /></label>
        </div>}
        {submission.personal && student !== EXPECTED && <p className="hint warning">Il foglio è personale: scegli un altro studente soltanto se ha usato il foglio stampato per un compagno.</p>}
        {submission.key && <label>Risposte <small>una lettera per domanda, «-» per la vuota; vuoto se non consegnate</small>
          <input className="answers-input" value={answers} onChange={event => setAnswers(event.target.value.toUpperCase())} maxLength={submission.key.length} spellCheck={false} />
        </label>}
        {openItems.length > 0 && <div className="points-row">{openItems.map(item => <label key={item.id}>{item.title}{item.points ? <small> su {item.points}</small> : null}
          <input value={points[item.id] ?? ''} inputMode="decimal" placeholder="es. 7+" onChange={event => setPoints({ ...points, [item.id]: event.target.value })} />
        </label>)}</div>}
        {openItems.length > 0 && <p className="hint">Punti degli esercizi aperti con i modificatori facoltativi <code>+</code>, <code>-</code> e <code>L</code>; vuoto se non ancora corretto.</p>}
        {error && <p role="alert" className="error">{error}</p>}
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button>Salva</button></div>
      </fieldset>
    </form>
  </Dialog>;
}

const SUBMISSION_MATCH: Record<NonNullable<ExamSubmission['studentMatch']>, string> = {
  personal: '', auto: 'riconosciuto', review: 'da confermare', manual: '', new: 'nuovo',
};

function SubmissionsSection({ exam, courseId, onChange }: { exam: Exam; courseId: string; onChange: (exam: Exam) => void }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [addCode, setAddCode] = useState('');
  const [recording, setRecording] = useState(false);
  const variants = new Map(exam.variants.map(variant => [variant.id, variant]));
  const coded = exam.variants.filter(variant => variant.code !== null);
  const openItems = exam.exercises.filter(item => item.kind === 'OPEN');
  const empty = exam.submissions.filter(item => !item.hasData);
  const withData = exam.submissions.length - empty.length;
  const current = exam.submissions.find(item => item.id === editing) ?? null;

  async function run(action: () => Promise<void>, failureText: string) {
    setPending(true); setError(''); setNotice('');
    try { await action(); }
    catch (failure) { setError(message(failure, failureText)); }
    finally { setPending(false); }
  }

  function add(event?: FormEvent) {
    event?.preventDefault();
    const variant = coded.find(item => String(item.code) === addCode.trim());
    if (coded.length && !variant) { setError(`Il codice ${addCode.trim()} non è una variante del compito.`); return; }
    void run(async () => {
      onChange(await mutateExam(operations.addExamSubmission, { examId: exam.id, variantId: variant?.id ?? null }, 'addExamSubmission'));
      setAdding(false); setAddCode('');
    }, 'Aggiunta non riuscita.');
  }

  function fromTable() {
    void run(async () => {
      const data = await graphql<{ createTableSubmissions: ExamMutation & { createdCount: number } }>(operations.createTableSubmissions, { examId: exam.id });
      const result = requireSuccess(data.createTableSubmissions);
      if (!result.exam) throw new Error('Compito non restituito dal server.');
      onChange(result.exam);
      setNotice(result.createdCount === 0 ? 'Tutti gli studenti della tabella hanno già un elaborato.' : result.createdCount === 1 ? 'Creato 1 elaborato.' : `Creati ${result.createdCount} elaborati.`);
    }, 'Creazione non riuscita.');
  }

  function remove(ids: string[], data: boolean) {
    const text = data
      ? `${ids.length === 1 ? 'L\'elaborato contiene' : `${ids.length} elaborati contengono`} risposte o punti. Eliminando:\n`
        + '• le risposte e i punti inseriti o confermati vanno persi;\n'
        + '• i fogli scansionati collegati tornano da rivedere e andranno ricollegati;\n'
        + '• la variante, se resta senza elaborati, diventa inutilizzata e può essere eliminata o riassegnata;\n'
        + '• i valori già registrati nella tabella restano, ma non si potranno più registrare di nuovo.\n'
        + 'Di solito basta correggere l\'elaborato. Eliminarlo comunque?'
      : ids.length === 1 ? 'Eliminare l\'elaborato senza dati?' : `Eliminare i ${ids.length} elaborati senza dati? Le varianti senza elaborati diventano inutilizzate.`;
    if (!window.confirm(text)) return;
    void run(async () => onChange(await mutateExam(operations.deleteExamSubmissions, { input: { examId: exam.id, submissionIds: ids, withData: data } }, 'deleteExamSubmissions')), 'Eliminazione non riuscita.');
  }

  const sorted = [...exam.submissions].sort((a, b) => (a.code ?? Infinity) - (b.code ?? Infinity)
    || submissionStudent(a, variants.get(a.variantId)).name.localeCompare(submissionStudent(b, variants.get(b.variantId)).name, 'it'));
  return <section className="exam-section">
    <div className="section-heading"><h2>Elaborati</h2>
      <div className="actions">
        {exam.tableId && !coded.length && exam.exercises.length > 0 && <button type="button" className="secondary" disabled={pending} title="Compito a variante unica: un elaborato senza dati per ogni studente della tabella che non ne ha uno" onClick={fromTable}>Uno per ogni studente della tabella</button>}
        {empty.length > 0 && <button type="button" className="secondary danger" disabled={pending} onClick={() => remove(empty.map(item => item.id), false)}>Elimina quelli senza dati</button>}
        {exam.exercises.length > 0 && <button type="button" className="secondary" disabled={pending} onClick={() => coded.length ? setAdding(value => !value) : add()}>+ Elaborato</button>}
        {exam.tableId && withData > 0 && <button type="button" disabled={pending} onClick={() => setRecording(true)}>Registra nella tabella…</button>}
      </div></div>
    <p className="hint">Un elaborato è il compito svolto da uno studente: variante, studente, risposte e punti degli esercizi aperti. Nasce senza dati con la stampa finale o qui, e riceve i dati dalla lettura ottica o dall'inserimento a mano. La tabella cambia soltanto con «Registra nella tabella».</p>
    {adding && <form className="inline-form" onSubmit={add}>
      <label>Codice della variante<input value={addCode} onChange={event => setAddCode(event.target.value)} inputMode="numeric" required autoFocus /></label>
      <button disabled={pending}>Aggiungi</button><button type="button" className="secondary" onClick={() => setAdding(false)}>Annulla</button>
      <small className="hint">Per esempio la fotocopia di un foglio data a un altro studente.</small>
    </form>}
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="notice">{notice}</p>}
    {!exam.submissions.length ? <p className="muted-text">Nessun elaborato. {coded.length ? 'Scegli «Stampa finale» quando scarichi i fogli da distribuire, oppure aggiungili a mano.' : exam.tableId ? 'Creane uno per ogni studente della tabella, oppure aggiungili a mano.' : 'Aggiungili a mano.'}</p>
      : <>
        <p className="variant-summary">{exam.submissions.length === 1 ? '1 elaborato' : `${exam.submissions.length} elaborati`}, {withData === 1 ? '1 con dati' : `${withData} con dati`}.</p>
        <div className="table-scroll"><table className="sheet codes-table submissions-table">
          <thead><tr><th>Codice</th><th>Studente</th><th>Matricola</th>{exam.exercises.some(item => item.kind === 'CHOICE') && <><th>Risposte</th><th>Punteggio</th></>}
            {openItems.map((item, index) => <th key={item.id} title={item.title}>Es. {exam.exercises.indexOf(item) + 1 || index + 1}</th>)}<th>Fonte</th><th /></tr></thead>
          <tbody>{sorted.map(item => {
            const variant = variants.get(item.variantId);
            const student = submissionStudent(item, variant);
            const points = new Map(item.points.map(entry => [entry.exerciseId, entry.value]));
            const match = item.studentMatch ? SUBMISSION_MATCH[item.studentMatch] : '';
            return <tr key={item.id}>
              <td className="code">{item.code ?? '—'}</td>
              <td>{student.name || <span className="muted">da identificare</span>}{match && <small className={item.studentMatch === 'review' ? 'match match-review' : 'match'}> {match}</small>}</td>
              <td>{student.matricola}</td>
              {exam.exercises.some(entry => entry.kind === 'CHOICE') && <><td className="key">{item.answers ?? <span className="muted">—</span>}</td><td>{item.score ?? ''}</td></>}
              {openItems.map(entry => <td key={entry.id}>{points.get(entry.id) ?? ''}</td>)}
              <td>{item.scanId ? <a href={scanHref(courseId, exam.id, item.scanId)}>pagina {item.page}</a> : item.hasData ? 'a mano' : ''}</td>
              <td className="row-actions">
                <button type="button" className="secondary small" disabled={pending} onClick={() => setEditing(item.id)}>Modifica</button>
                <button type="button" className="secondary small danger" disabled={pending} onClick={() => remove([item.id], item.hasData)}>Elimina</button>
              </td>
            </tr>;
          })}</tbody>
        </table></div>
      </>}
    {current && <SubmissionDialog exam={exam} submission={current} variant={variants.get(current.variantId)} onChange={onChange} onClose={() => setEditing(null)} />}
    {recording && <Dialog large title="Registra nella tabella" onClose={() => setRecording(false)}>
      <RecordPanel examId={exam.id} />
    </Dialog>}
  </section>;
}

/** Link pubblico, senza login, con le risposte giuste di ogni codice compito. Il codice del link
 * si crea una volta e non cambia attivando o disattivando il link: il QR si stampa prima della prova. */
function AnswersLinkSection({ exam, onChange }: { exam: Exam; onChange: (exam: Exam) => void }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);
  const url = exam.answersToken ? `${window.location.origin}/r/${exam.answersToken}` : '';

  async function run(operation: string, field: string, variables: Record<string, unknown> = {}) {
    setPending(true); setError(''); setCopied(false);
    try { onChange(await mutateExam(operation, { examId: exam.id, ...variables }, field)); }
    catch (failure) { setError(message(failure, 'Operazione non riuscita.')); }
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

  async function downloadQr() {
    setPending(true); setError('');
    try { await downloadFile(`/exams/${encodeURIComponent(exam.id)}/answers-qr`, 'risposte-qr.pdf'); }
    catch (failure) { setError(message(failure, 'Scaricamento non riuscito.')); }
    finally { setPending(false); }
  }

  return <section className="exam-section">
    <div className="section-heading"><h2>Risposte per gli studenti</h2>
      {!exam.answersToken
        ? <button type="button" disabled={pending} onClick={() => void run(operations.createExamAnswersLink, 'createExamAnswersLink')}>Crea link</button>
        : exam.answersEnabled
          ? <button type="button" className="secondary danger" disabled={pending} onClick={() => void run(operations.setExamAnswersLink, 'setExamAnswersLink', { enabled: false })}>Disattiva link</button>
          : <button type="button" disabled={pending} onClick={() => void run(operations.setExamAnswersLink, 'setExamAnswersLink', { enabled: true })}>Attiva link</button>}</div>
    {exam.answersToken
      ? <><p className="answers-link"><a href={url} target="_blank" rel="noreferrer">{url}</a>
          <span className={exam.answersEnabled ? 'answers-state active' : 'answers-state'}>{exam.answersEnabled ? 'Attivo' : 'Non attivo'}</span>
          <button type="button" className="secondary" onClick={() => void copy()}>{copied ? 'Copiato' : 'Copia'}</button>
          <button type="button" className="secondary" disabled={pending} onClick={() => void downloadQr()}>Scarica QR (PDF)</button>
          <button type="button" className="secondary danger" disabled={pending} onClick={remove}>Elimina link</button></p>
        <p className="hint">{exam.answersEnabled
          ? 'Chiunque abbia il link, anche senza login, inserendo un codice compito vede le lettere giuste nell\'ordine del foglio; non vede testi né nomi degli studenti. Il link resta attivo finché non lo disattivi.'
          : 'Il link non mostra ancora nulla: attivarlo a prova conclusa. Attivando e disattivando il link l\'indirizzo resta lo stesso, quindi il QR si può stampare subito.'}
          {' '}Il PDF contiene il QR e, più in piccolo, le risposte giuste di ogni codice compito: non mostrarlo prima della fine della prova.</p></>
      : <p className="hint">Il link permetterà a chi lo apre, anche senza login, di vedere le risposte giuste di un codice compito. Si crea disattivato: si può stampare subito il QR e attivare il link a prova conclusa.</p>}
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

function ScansSection({ exam, courseId }: { exam: Exam; courseId: string }) {
  const [scans, setScans] = useState<ExamScan[] | null>(null);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState('');
  const [uploading, setUploading] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const active = scans?.some(scan => scan.status === 'queued' || scan.status === 'running') ?? false;

  useEffect(() => {
    let current = true;
    graphql<{ examScans: ExamScan[] }>(operations.examScans, { examId: exam.id }).then(
      data => { if (current) { setScans(data.examScans); setError(''); } },
      failure => { if (current) setError(message(failure, 'Caricamento non riuscito.')); },
    );
    return () => { current = false; };
  }, [exam.id, revision]);

  // Durante l'elaborazione l'elenco si aggiorna da solo.
  useEffect(() => {
    if (!active) return;
    const timer = setTimeout(() => setRevision(value => value + 1), 1500);
    return () => clearTimeout(timer);
  }, [active, scans]);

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
    <p className="hint">Scansione dei fogli compilati in un unico PDF, a 300 dpi in scala di grigi, con il foglio intero. Per ogni variante si usano le posizioni delle caselle della sua ultima stampa. Ogni foglio letto alimenta l'elaborato senza dati del suo codice; i fogli di codici già elaborati, di varianti inutilizzate o sconosciuti restano da rivedere.</p>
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
  const back = <a className="back" href={courseHref(courseId)}>‹ {course?.name ?? 'Corso'}</a>;
  if (notFound || (exam && exam.courseId !== courseId)) return <NotFound text="Compito non trovato." />;
  if (loadError || courses.error || tables.error) return <>{back}<LoadError text={loadError || courses.error || tables.error} onRetry={() => setRevision(value => value + 1)} /></>;
  if (!exam || courses.loading || tables.loading) return <p role="status">Caricamento…</p>;

  return <>
    {back}
    <div className="page-heading"><div><h1>{exam.title}</h1>
      <p>{TEMPLATE_NAMES[exam.template]}{course ? ` · ${courseDetails(course)}` : ''}{exam.date ? ` · ${formatDate(exam.date)}` : ''} · {exam.exercises.length} esercizi · {variantsText(exam.variants.length)} · {exam.submissions.length === 1 ? '1 elaborato' : `${exam.submissions.length} elaborati`}</p></div>
      <button type="button" className="secondary danger" onClick={() => void remove()}>Elimina compito</button></div>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="exam-layout">
      <SettingsForm key={exam.id} exam={exam} tables={tables.items} onSaved={setExam} />
      <ExercisesSection exam={exam} onChange={setExam} />
      <VariantsSection exam={exam} tables={tables.items} onChange={setExam} />
      <SubmissionsSection exam={exam} courseId={courseId} onChange={setExam} />
      {(exam.answersToken || (exam.variants.some(variant => variant.code !== null) && exam.exercises.some(item => item.kind === 'CHOICE'))) && <AnswersLinkSection exam={exam} onChange={setExam} />}
      {exam.template === 'A4' && <ScansSection exam={exam} courseId={courseId} />}
    </div>
  </>;
}
