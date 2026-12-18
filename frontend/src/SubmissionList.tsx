import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { graphql, mutateExam, operations, requireSuccess } from './api';
import type { Exam, ExamMutation, ExamScan, ExamSubmission, ExamVariant, MutationResult, ScanSheet } from './api';
import Dialog from './Dialog';
import RecordPanel, { recordSummaryText } from './RecordPanel';
import { message, openPdf, scanHref } from './common';

/* Elenco unico degli elaborati del compito, con i fogli scansionati che non ne hanno uno.
 * La pagina del compito mostra tutto; quella della scansione soltanto le righe dei suoi fogli. */

type Status = ScanSheet['status'] | 'manual' | 'empty';
const STATUS_LABELS: Record<Status, string> = { processing: 'in lettura', ok: 'letto', review: 'da rivedere', reviewed: 'rivisto', error: 'illeggibile', discarded: 'scartato', manual: 'a mano', empty: 'senza dati' };
const QUESTION_LABELS: Record<string, string> = {
  answered: 'risposta', corrected: 'correzione complementare', cancelled: 'annullata', blank: 'vuota', multiple: 'più caselle', uncertain: 'segno incerto',
};

type Student = { id: string; matricola: string | null; lastName: string; firstName: string };

export const MATCH_LABELS: Record<NonNullable<ScanSheet['studentMatch']>, string> = { personal: 'previsto', auto: 'riconosciuto', review: 'da confermare', manual: 'scelto a mano', new: 'nuovo studente' };

/** Dati dello studente nuovo: quelli corretti a mano, altrimenti la lettura della scrittura. */
function newStudentData(sheet: ScanSheet) {
  if (sheet.newStudent) return { matricola: sheet.newStudent.matricola ?? '', lastName: sheet.newStudent.lastName, firstName: sheet.newStudent.firstName };
  const read = sheet.handwriting;
  return { matricola: (read?.matricola ?? '').replace(/\D/g, ''), lastName: read?.lastName.trim() ?? '', firstName: read?.firstName.trim() ?? '' };
}

function studentName(sheet: ScanSheet) {
  if (!sheet.submissionId) return '—';
  if (sheet.studentMatch === 'personal') return [sheet.lastName, sheet.firstName].filter(Boolean).join(' ') || '—';
  if (sheet.studentMatch === 'new') {
    const data = newStudentData(sheet);
    return `${data.lastName} ${data.firstName}`.trim() || 'nuovo';
  }
  if (!sheet.student) return sheet.studentMatch === 'manual' ? 'nessuno' : 'anonimo';
  const data = sheet.studentUpdate ?? sheet.student;
  return `${data.lastName} ${data.firstName}`.trim();
}

/** Dati da aggiornare indicati sul foglio e diversi da quelli attuali della tabella. */
const updatePending = (sheet: ScanSheet) => !!sheet.studentUpdate && !!sheet.student && (sheet.studentUpdate.lastName !== sheet.student.lastName
  || sheet.studentUpdate.firstName !== sheet.student.firstName || (sheet.studentUpdate.matricola ?? null) !== (sheet.student.matricola ?? null));

/** Matricola nell'elenco: quella da aggiornare nella tabella, se indicata sul foglio. */
function studentMatricola(sheet: ScanSheet) {
  if (!sheet.submissionId) return '';
  if (sheet.studentMatch === 'personal') return sheet.matricola ?? '';
  if (sheet.studentMatch === 'new') return newStudentData(sheet).matricola;
  return sheet.studentUpdate ? sheet.studentUpdate.matricola ?? '' : sheet.student?.matricola ?? '';
}

const NEW = '__new__';
const NEW_SUBMISSION = '__submission__';
const DISCARD = '__discard__';

type NewStudent = { matricola: string; lastName: string; firstName: string };

/** Intestazione scritta a mano e scelta dello studente della tabella per l'elaborato del foglio. */
function StudentFields({ sheet, students, rowId, onRowId, newStudent, onNewStudent, update, onUpdate, disabled }: {
  sheet: ScanSheet; students: Student[] | null; rowId: string; onRowId: (value: string) => void;
  newStudent: NewStudent; onNewStudent: (value: NewStudent) => void; update: NewStudent | null; onUpdate: (value: NewStudent | null) => void; disabled: boolean;
}) {
  const [image, setImage] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    let active = true;
    graphql<{ scanSheetHeaderImage: string | null }>(operations.scanSheetHeaderImage, { id: sheet.id }).then(
      data => { if (active) setImage(data.scanSheetHeaderImage); }, () => { if (active) setImage(null); });
    return () => { active = false; };
  }, [sheet.id]);
  const same = rowId === NEW ? (students ?? []).find(student => student.matricola && student.matricola === newStudent.matricola.trim()) : undefined;
  const chosen = rowId && rowId !== NEW ? (students ?? []).find(student => student.id === rowId) : undefined;
  const taken = chosen && update ? (students ?? []).find(student => student.id !== chosen.id && student.matricola && student.matricola === update.matricola.trim()) : undefined;

  return <div className="student-choice">
    {image === undefined ? <p role="status">Caricamento dell'intestazione…</p>
      : image ? <img alt={`Intestazione del foglio a pagina ${sheet.page}`} src={`data:image/jpeg;base64,${image}`} />
      : <p className="muted-text">Intestazione non disponibile.</p>}
    {sheet.handwriting && <p className="hint">Letto: {sheet.handwriting.lastName || '—'} · {sheet.handwriting.firstName || '—'} · {sheet.handwriting.matricola || '—'}
      {sheet.matchMargin !== null && ` · scarto dal secondo candidato ${sheet.matchMargin.toLocaleString('it')}`}</p>}
    <label>Studente{sheet.studentToConfirm && <small className="match match-review"> da confermare</small>}
      <select value={rowId} disabled={!students || disabled} onChange={event => onRowId(event.target.value)}>
        <option value="">Nessuno</option>
        <option value={NEW}>Nuovo studente, da aggiungere alla tabella</option>
        {(students ?? []).map(student => <option key={student.id} value={student.id}>{student.lastName} {student.firstName}{student.matricola ? ` · ${student.matricola}` : ''}</option>)}
      </select></label>
    {rowId === NEW && <>
      <div className="new-student">
        <label>Cognome<input value={newStudent.lastName} maxLength={200} disabled={disabled} onChange={event => onNewStudent({ ...newStudent, lastName: event.target.value })} /></label>
        <label>Nome<input value={newStudent.firstName} maxLength={200} disabled={disabled} onChange={event => onNewStudent({ ...newStudent, firstName: event.target.value })} /></label>
        <label>Matricola<input value={newStudent.matricola} maxLength={64} inputMode="numeric" disabled={disabled} onChange={event => onNewStudent({ ...newStudent, matricola: event.target.value })} /></label>
      </div>
      {same ? <p className="hint warning">La matricola è già nella tabella, di {same.lastName} {same.firstName}: se è lo stesso studente sceglierlo dall'elenco.</p>
        : <p className="hint">Dati letti dalla scrittura, da correggere guardando l'intestazione.</p>}
    </>}
    {chosen && !update && <p className="hint">Nella tabella: {chosen.lastName} {chosen.firstName} · {chosen.matricola ?? 'matricola mancante'}{' '}
      <button type="button" className="link-button" disabled={disabled}
        onClick={() => onUpdate({
          // Matricola mancante nella tabella: si propone quella letta sul foglio, da controllare.
          matricola: chosen.matricola ?? (sheet.handwriting?.matricola ?? '').replace(/\D/g, ''), lastName: chosen.lastName, firstName: chosen.firstName,
        })}>Aggiorna i dati nella tabella</button></p>}
    {chosen && update && <>
      <p className="hint">Dati da aggiornare nella tabella, per esempio una matricola mancante o un nome sbagliato:{' '}
        <button type="button" className="link-button" disabled={disabled} onClick={() => onUpdate(null)}>Non aggiornare</button></p>
      <div className="new-student">
        <label>Cognome<input value={update.lastName} maxLength={200} disabled={disabled} onChange={event => onUpdate({ ...update, lastName: event.target.value })} /></label>
        <label>Nome<input value={update.firstName} maxLength={200} disabled={disabled} onChange={event => onUpdate({ ...update, firstName: event.target.value })} /></label>
        <label>Matricola<input value={update.matricola} maxLength={64} inputMode="numeric" disabled={disabled} onChange={event => onUpdate({ ...update, matricola: event.target.value })} /></label>
      </div>
      {taken ? <p className="hint warning">La matricola è già di {taken.lastName} {taken.firstName} nella tabella.</p>
        : <p className="hint">Nella tabella: {chosen.lastName} {chosen.firstName} · {chosen.matricola ?? 'matricola mancante'}.{!chosen.matricola && sheet.handwriting?.matricola ? ' La matricola proposta è quella letta sul foglio: controllala sull\'intestazione.' : ''} La riga cambia soltanto con «Registra nella tabella», confermando l'aggiornamento.</p>}
    </>}
  </div>;
}

/** Risposte con l'esito di ciascuna rispetto alla chiave. */
function Answers({ answers, answerKey }: { answers: string | null; answerKey: string | null }) {
  if (!answers) return <span className="muted">—</span>;
  return <span className="answers">{[...answers].map((letter, index) => {
    const state = letter === '*' || letter === '?' ? 'doubt' : letter === '-' ? 'blank' : !answerKey ? '' : letter === answerKey[index] ? 'right' : 'wrong';
    return <span key={index} className={state} title={`Domanda ${index + 1}`}>{letter}</span>;
  })}</span>;
}

const LETTERS = 'ABCDEFGHIJ';
const QUESTIONS_PER_BLOCK = 10;

/** Lettura delle domande come sul foglio stampato: una colonna per domanda, le caselle in verticale. */
function QuestionTable({ sheet }: { sheet: ScanSheet }) {
  const options = Math.max(...sheet.questions.map(question => question.levels.length));
  const blocks = Array.from({ length: Math.ceil(sheet.questions.length / QUESTIONS_PER_BLOCK) }, (_, block) => block * QUESTIONS_PER_BLOCK);
  const doubt = (index: number) => ['multiple', 'uncertain'].includes(sheet.questions[index].status) ? 'doubt' : undefined;
  return <div className="question-blocks">{blocks.map(start => {
    const indices = sheet.questions.slice(start, start + QUESTIONS_PER_BLOCK).map((_, offset) => start + offset);
    return <table key={start} className="question-table">
      <thead><tr><th scope="row">Domanda</th>{indices.map(index => <th key={index} className={doubt(index)}>{index + 1}</th>)}</tr></thead>
      <tbody>
        <tr><th scope="row">Lettura</th>{indices.map(index => {
          const question = sheet.questions[index];
          const label = QUESTION_LABELS[question.status] ?? question.status;
          return <td key={index} className={doubt(index)} title={question.suggestion ? `${label}, proposta ${question.suggestion}` : label}>
            {sheet.readAnswers?.[index]}{question.suggestion && <small>→{question.suggestion}</small>}</td>;
        })}</tr>
        {Array.from({ length: options }, (_, option) => <tr key={option} className="levels">
          {option === 0 && <th scope="row" rowSpan={options}>Annerimento</th>}
          {indices.map(index => {
            const level = sheet.questions[index].levels[option];
            return <td key={index} className={doubt(index)}>{level !== undefined && <span title={`${LETTERS[option]}: ${level}`}
              style={{ opacity: Math.min(1, Math.max(0.12, level)) }}>{LETTERS[option]}</span>}</td>;
          })}
        </tr>)}
      </tbody>
    </table>;
  })}</div>;
}

/** Revisione di un foglio: studente (codici anonimi) e risposte, confermati insieme. */
function SheetReview({ sheet, tableId, reading, onSaved, onClose, onDirty }: {
  sheet: ScanSheet; tableId: string | null;
  /** Una scansione del compito è in lettura: elaborati e fogli non si modificano fino al termine. */
  reading: boolean;
  onSaved: () => void; onClose: () => void; onDirty: (dirty: boolean) => void;
}) {
  const [image, setImage] = useState<string | null | undefined>(undefined);
  const [students, setStudents] = useState<Student[] | null>(null);
  // Elaborato a cui appartiene un foglio non collegato: '' da scegliere, NEW_SUBMISSION, DISCARD o l'id di un elaborato.
  // Durante la lettura il foglio si guarda soltanto: abbinamenti e duplicati non sono ancora definitivi.
  const processing = sheet.status === 'processing';
  const unlinked = !processing && (sheet.linkIssue !== null || sheet.status === 'discarded');
  const [link, setLink] = useState('');
  const linking = unlinked && link !== '' && link !== DISCARD;
  const withStudent = !processing && tableId !== null && !sheet.personal && sheet.code !== null && (sheet.submissionId !== null || linking);
  const withAnswers = !processing && sheet.code !== null && sheet.key !== null && (sheet.submissionId !== null || linking);
  // Le letture incerte entrano nel campo con la risposta proposta, spesso giusta: basta confermare.
  const savedAnswers = sheet.reviewedAnswers ?? [...sheet.readAnswers ?? ''].map((letter, index) =>
    letter === '?' ? sheet.questions[index]?.suggestion ?? '' : letter === '*' ? '' : letter).join('');
  const savedRowId = sheet.studentMatch === 'new' ? NEW : sheet.student?.rowId ?? '';
  const savedNew = newStudentData(sheet);
  const [answers, setAnswers] = useState(savedAnswers);
  const [rowId, setRowId] = useState(savedRowId);
  const [newStudent, setNewStudent] = useState<NewStudent>(savedNew);
  const savedUpdate: NewStudent | null = sheet.studentUpdate ? { ...sheet.studentUpdate, matricola: sheet.studentUpdate.matricola ?? '' } : null;
  const [update, setUpdate] = useState<NewStudent | null>(savedUpdate);
  const sameData = (a: NewStudent | null, b: NewStudent | null) => a === b || (!!a && !!b && a.lastName === b.lastName && a.firstName === b.firstName && a.matricola.trim() === b.matricola.trim());
  const [pending, setPending] = useState(false);
  const busy = pending || reading;
  const [error, setError] = useState('');

  const answersChanged = withAnswers && answers !== savedAnswers;
  const studentChanged = withStudent && (rowId !== savedRowId || (rowId === NEW && (sheet.studentMatch !== 'new'
    || newStudent.lastName !== savedNew.lastName || newStudent.firstName !== savedNew.firstName || newStudent.matricola !== savedNew.matricola))
    || (rowId !== NEW && rowId !== '' && !sameData(update, rowId === savedRowId ? savedUpdate : null)));
  useEffect(() => { onDirty(answersChanged || studentChanged || link !== ''); }, [answersChanged, studentChanged, link, onDirty]);
  const sendAnswers = withAnswers && (sheet.answersToReview || answersChanged || linking);
  const sendStudent = withStudent && (sheet.studentToConfirm || studentChanged);

  useEffect(() => {
    let active = true;
    graphql<{ scanSheetImage: string | null }>(operations.scanSheetImage, { id: sheet.id }).then(
      data => { if (active) setImage(data.scanSheetImage); }, () => { if (active) setImage(null); });
    if (withStudent && tableId) graphql<{ studentRows: Student[] }>(operations.scanStudents, { tableId }).then(
      data => { if (active) setStudents([...data.studentRows].sort((a, b) => `${a.lastName} ${a.firstName}`.localeCompare(`${b.lastName} ${b.firstName}`, 'it'))); },
      failure => { if (active) setError(message(failure, 'Caricamento degli studenti non riuscito.')); });
    return () => { active = false; };
  }, [sheet.id, tableId, withStudent]);

  async function send(operation: 'confirmScanSheet' | 'reviewScanSheet' | 'assignScanSheetStudent', input: Record<string, unknown>, close: boolean) {
    setPending(true); setError('');
    try {
      const data = await graphql<Record<string, MutationResult<{ scan: ExamScan | null }>>>(operations[operation], { input: { id: sheet.id, ...input } });
      const result = requireSuccess(data[operation]);
      if (!result.scan) throw new Error('Scansione non restituita dal server.');
      onSaved();
      if (close) onClose();
    } catch (failure) { setError(message(failure, 'Salvataggio non riuscito.')); }
    finally { setPending(false); }
  }

  function confirm() {
    if (!sendAnswers && !sendStudent && !link) { onClose(); return; }
    const input: Record<string, unknown> = {};
    if (link) input.link = link === NEW_SUBMISSION ? { new: true } : link === DISCARD ? { discard: true } : { submissionId: link };
    if (sendAnswers) input.answers = answers;
    if (sendStudent) input.student = rowId === NEW
      ? { new: true, newStudent: { ...newStudent, matricola: newStudent.matricola.trim() || null } }
      : { rowId: rowId || null, ...(rowId ? { update: update ? { ...update, matricola: update.matricola.trim() || null } : null } : {}) };
    void send('confirmScanSheet', input, true);
  }

  const notes: string[] = [];
  if (reading && !processing) notes.push('Una scansione del compito è in lettura: il foglio si potrà rivedere quando la lettura sarà finita, perché al termine si abbinano gli studenti di tutto il compito.');
  if (processing) notes.push('La scansione è ancora in lettura: abbinamento degli studenti e controllo dei codici ripetuti avvengono al termine. Il foglio si potrà rivedere quando la lettura sarà finita.');
  else if (sheet.linkIssue === 'unknown') notes.push(`Il codice ${sheet.code} non è una variante del compito: probabilmente è stato letto male. Il foglio non si può correggere: scartalo, oppure inserisci i risultati a mano nell'elaborato giusto, dalla pagina del compito.`);
  if (unlinked && sheet.linkIssue === 'unused') notes.push(`La variante ${sheet.code} è in bozza: non ha elaborati, cioè non risulta distribuita. Può essere un errore di lettura del codice, oppure il foglio è stato distribuito senza rendere definitiva la variante: in questo caso crea l'elaborato.`);
  if (unlinked && sheet.linkIssue === 'taken') notes.push(`Il codice ${sheet.code} ha già un elaborato con dati o letto in un altro foglio. Se è lo stesso foglio scansionato di nuovo, scegli quale lettura tenere; se è una fotocopia data a un altro studente, crea un nuovo elaborato.`);
  if (sheet.status === 'discarded') notes.push('Il foglio è scartato: non alimenta nessun elaborato. Puoi ricollegarlo scegliendo un elaborato.');
  if (sheet.answersToReview) notes.push('Controlla le risposte: la lettura di alcune caselle è incerta (colonne in giallo nella tabella delle domande). Per i segni incerti il campo «Risposte» contiene già la risposta proposta: se è giusta basta confermare, altrimenti correggi le lettere, una per domanda, «-» per la vuota.');
  if (sheet.studentToConfirm) notes.push(sheet.student
    ? 'Controlla se il nome scritto nell\'intestazione corrisponde allo studente proposto. Se non è lui, sceglilo dall\'elenco; se non è nella tabella, scegli «Nuovo studente» e correggi cognome, nome e matricola.'
    : 'Scegli dall\'elenco lo studente che ha scritto l\'intestazione; se non è nella tabella, scegli «Nuovo studente» e correggi cognome, nome e matricola.');
  if (!notes.length && sheet.status !== 'error' && !processing) notes.push(withStudent
    ? 'Il foglio non richiede revisioni, ma puoi comunque correggere lo studente e le risposte guardando la scansione.'
    : 'Il foglio non richiede revisioni, ma puoi comunque correggere le risposte guardando la scansione.');

  return <div className="sheet-review">
    <div className="sheet-image">
      {image === undefined ? <p role="status">Caricamento dell'immagine…</p>
        : image ? <img alt={`Foglio a pagina ${sheet.page}`} src={`data:image/jpeg;base64,${image}`} />
        : <p className="muted-text">Immagine non disponibile.</p>}
    </div>
    <form className="sheet-details" onSubmit={event => { event.preventDefault(); confirm(); }}>
      <div className={sheet.status === 'review' ? 'review-notes pending' : 'review-notes'}>
        {notes.map((note, index) => <p key={index}>{note}</p>)}
        {withAnswers && <p className="muted-text">«Conferma» salva risposte e studente nell'elaborato del foglio. La tabella non cambia finché non premi «Registra nella tabella» nella pagina del compito, che mostra un riepilogo da confermare.</p>}
      </div>
      {(unlinked && sheet.code !== null) && <fieldset className="link-choice" disabled={busy}>
        <legend>Elaborato del foglio</legend>
        {sheet.linkChoices.map(choice => <label key={choice.submissionId} className="check"><input type="radio" name="link" checked={link === choice.submissionId} onChange={() => setLink(choice.submissionId)} />
          È lo stesso foglio dell'elaborato {choice.student ? `di ${choice.student}` : 'senza studente'}{choice.page !== null ? ` (pagina ${choice.page})` : ''}: {choice.hasData ? 'sostituisci i suoi dati con questa lettura' : 'collega questo foglio'}</label>)}
        {sheet.linkIssue !== 'unknown' && <label className="check"><input type="radio" name="link" checked={link === NEW_SUBMISSION} onChange={() => setLink(NEW_SUBMISSION)} />
          {sheet.linkIssue === 'unused' ? 'Crea l\'elaborato: il foglio è stato distribuito' : 'Nuovo elaborato dello stesso codice: un altro studente (per esempio una fotocopia)'}</label>}
        {sheet.status !== 'discarded' && <label className="check"><input type="radio" name="link" checked={link === DISCARD} onChange={() => setLink(DISCARD)} />Scarta il foglio</label>}
      </fieldset>}
      {withStudent && <StudentFields sheet={sheet} students={students} rowId={rowId}
        onRowId={value => { setRowId(value); setUpdate(value === savedRowId ? savedUpdate : null); }}
        newStudent={newStudent} onNewStudent={setNewStudent} update={update} onUpdate={setUpdate} disabled={busy} />}
      {sheet.error && <p className="error">{sheet.error}</p>}
      {sheet.warnings.length > 0 && <ul className="sheet-warnings">{sheet.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      {sheet.questions.length > 0 && <QuestionTable sheet={sheet} />}
      {withAnswers && <label>Risposte{sheet.answersToReview && <small className="match match-review"> da rivedere</small>} <small>una lettera per domanda, «-» per la vuota</small>
        <input className="answers-input" value={answers} disabled={busy} onChange={event => setAnswers(event.target.value.toUpperCase())} maxLength={sheet.key!.length} spellCheck={false} />
      </label>}
      {error && <p role="alert" className="error">{error}</p>}
      <div className="form-actions">
        {withStudent && (sheet.studentMatch === 'manual' || sheet.studentMatch === 'new') && sheet.handwriting && <button type="button" className="secondary" disabled={busy}
          onClick={() => void send('assignScanSheetStudent', { automatic: true }, false)}>Torna al riconoscimento</button>}
        {sheet.reviewedAnswers && !processing && <button type="button" className="secondary" disabled={busy} onClick={() => void send('reviewScanSheet', { answers: null }, false)}>Torna alla lettura ottica</button>}
        {(answersChanged || studentChanged || link !== '') && <small className="unsaved" role="status">Modifiche non salvate</small>}
        {(withAnswers || withStudent || unlinked) && <button disabled={busy || (unlinked && !link) || (sendAnswers && answers.length !== sheet.key!.length) || (sendStudent && !students)}>Conferma</button>}
      </div>
    </form>
  </div>;
}

type ExamStudent = { id: string; matricola: string | null; lastName: string; firstName: string };

/** Studente dell'elaborato da mostrare: nuovo, dalla tabella (con i dati da aggiornare) o previsto dalla variante personalizzata. */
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

/** Inserimento a mano di studente, risposte e punti di un elaborato senza foglio scansionato. */
function SubmissionForm({ exam, submission, variant, reading, onChange, onClose }: {
  exam: Exam; submission: ExamSubmission; variant: ExamVariant | undefined; reading: boolean; onChange: (exam: Exam) => void; onClose: () => void;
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
  return <form onSubmit={submit} className="submission-form">
      {reading && <p className="hint warning">Una scansione del compito è in lettura: l'elaborato si potrà modificare quando la lettura sarà finita.</p>}
      <fieldset disabled={pending || reading}>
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
        {submission.personal && student !== EXPECTED && <p className="hint warning">Il foglio è personalizzato: scegli un altro studente soltanto se ha usato il foglio stampato per un compagno.</p>}
        {submission.key && <label>Risposte <small>una lettera per domanda, «-» per la vuota; vuoto se non consegnate</small>
          <input className="answers-input" value={answers} onChange={event => setAnswers(event.target.value.toUpperCase())} maxLength={submission.key.length} spellCheck={false} />
        </label>}
        {openItems.length > 0 && <div className="points-row">{openItems.map(item => <label key={item.id}>{item.title}{item.points ? <small> su {item.points}</small> : null}
          <input value={points[item.id] ?? ''} inputMode="decimal" placeholder="es. 7+" onChange={event => setPoints({ ...points, [item.id]: event.target.value })} />
        </label>)}</div>}
        {openItems.length > 0 && <p className="hint">Punti degli esercizi aperti con i modificatori facoltativi <code>+</code>, <code>-</code> e <code>L</code>; vuoto se non ancora corretto.</p>}
        {error && <p role="alert" className="error">{error}</p>}
        <div className="dialog-actions"><button type="button" className="secondary" onClick={onClose}>Annulla</button><button disabled={pending || reading}>Salva</button></div>
      </fieldset>
    </form>;
}

const SUBMISSION_MATCH: Record<NonNullable<ExamSubmission['studentMatch']>, string> = {
  personal: '', auto: 'riconosciuto', review: 'da confermare', manual: '', new: 'nuovo',
};
type Filter = 'all' | 'review' | 'error' | 'empty' | 'discarded';
const FILTER_LABELS: Record<Filter, string> = { all: 'Tutti', review: 'Da rivedere', error: 'Illeggibili', empty: 'Senza dati', discarded: 'Scartati' };

/** Riga dell'elenco: un elaborato, con il foglio che lo alimenta se c'è, oppure un foglio senza elaborato. */
type Row = { id: string; submission: ExamSubmission | null; sheet: ScanSheet | null; status: Status };

function rowStatus(submission: ExamSubmission | null, sheet: ScanSheet | null): Status {
  if (sheet) return sheet.status;
  if (submission?.studentMatch === 'review') return 'review';
  return submission?.hasData ? 'manual' : 'empty';
}

function buildRows(exam: Exam, sheets: ScanSheet[]): Row[] {
  const byId = new Map(sheets.map(sheet => [sheet.id, sheet]));
  const used = new Set<string>();
  const rows: Row[] = exam.submissions.map(submission => {
    const sheet = submission.sheetId ? byId.get(submission.sheetId) ?? null : null;
    if (sheet) used.add(sheet.id);
    return { id: submission.id, submission, sheet, status: rowStatus(submission, sheet) };
  });
  for (const sheet of sheets) if (!used.has(sheet.id)) rows.push({ id: `sheet:${sheet.id}`, submission: null, sheet, status: rowStatus(null, sheet) });
  return rows;
}

const matches = (row: Row, filter: Filter) => filter === 'all' ? row.status !== 'discarded' : row.status === filter;

function rowStudent(row: Row, variants: Map<string, ExamVariant>): { name: string; matricola: string; match: string; review: boolean; update: boolean } {
  if (row.sheet) {
    if (!row.sheet.submissionId) return { name: '—', matricola: '', match: '', review: false, update: false };
    const match = row.sheet.studentMatch;
    return { name: row.sheet.code === null ? '—' : studentName(row.sheet), matricola: studentMatricola(row.sheet),
      match: match ? MATCH_LABELS[match] : '', review: match === 'review', update: updatePending(row.sheet) };
  }
  const submission = row.submission!;
  const student = submissionStudent(submission, variants.get(submission.variantId));
  return { ...student, match: submission.studentMatch ? SUBMISSION_MATCH[submission.studentMatch] : '', review: submission.studentMatch === 'review', update: false };
}

/** Titolo della finestra: pagina e codice del foglio, oppure codice dell'elaborato. */
function rowTitle(row: Row) {
  const code = row.submission?.code ?? row.sheet?.code ?? null;
  if (row.sheet) return `Pagina ${row.sheet.page}${code !== null ? ` · codice ${code}` : ''} · ${STATUS_LABELS[row.status]}`;
  return code !== null ? `Elaborato del codice ${code}` : 'Elaborato';
}

export default function SubmissionList({ exam, courseId, scanId, version = 0, onChange, onReload }: {
  exam: Exam; courseId: string;
  /** Soltanto le righe dei fogli di questa scansione, senza le azioni sugli elaborati. */
  scanId?: string;
  /** Cambia quando i fogli possono essere cambiati altrove, per esempio durante una lettura. */
  version?: number;
  onChange: (exam: Exam) => void;
  /** Ricarica il compito (e la scansione) dopo la revisione di un foglio. */
  onReload: () => void;
}) {
  const [sheets, setSheets] = useState<ScanSheet[] | null>(null);
  const [sheetsVersion, setSheetsVersion] = useState(0);
  const [filter, setFilter] = useState<Filter>('all');
  const [open, setOpen] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [adding, setAdding] = useState(false);
  const [addCode, setAddCode] = useState('');
  const [recording, setRecording] = useState(false);
  // Modifiche non salvate nella finestra aperta: chiudere o passare a un'altra riga chiede conferma.
  const dirty = useRef(false);
  const onDirty = useCallback((value: boolean) => { dirty.current = value; }, []);
  const show = useCallback((id: string | null) => {
    if (dirty.current && !window.confirm('Chiudere senza salvare le modifiche?')) return;
    dirty.current = false;
    setOpen(id);
  }, []);

  useEffect(() => {
    let active = true;
    graphql<{ examSheets: ScanSheet[] }>(operations.examSheets, { examId: exam.id }).then(
      data => { if (active) setSheets(data.examSheets); },
      failure => { if (active) setError(message(failure, 'Caricamento dei fogli non riuscito.')); });
    return () => { active = false; };
  }, [exam.id, version, sheetsVersion]);

  const variants = new Map(exam.variants.map(variant => [variant.id, variant]));
  const coded = exam.variants.filter(variant => variant.code !== null);
  const openItems = exam.exercises.filter(item => item.kind === 'OPEN');
  const withChoice = exam.exercises.some(item => item.kind === 'CHOICE');

  /** Foglio della variante dell'elaborato con le risposte date, in una nuova scheda. */
  function openSheet(submission: ExamSubmission) {
    setError('');
    openPdf(`/exams/${exam.id}/submissions/${submission.id}/pdf`).catch(failure => setError(message(failure, 'Apertura del foglio non riuscita.')));
  }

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
        + '• la variante, se resta senza elaborati, torna in bozza e può essere eliminata o riassegnata;\n'
        + '• i valori già registrati nella tabella restano, ma non si potranno più registrare di nuovo.\n'
        + 'Di solito basta correggere l\'elaborato. Eliminarlo comunque?'
      : ids.length === 1 ? 'Eliminare l\'elaborato senza dati?' : `Eliminare i ${ids.length} elaborati senza dati? Le varianti senza elaborati tornano in bozza.`;
    if (!window.confirm(text)) return;
    void run(async () => {
      onChange(await mutateExam(operations.deleteExamSubmissions, { input: { examId: exam.id, submissionIds: ids, withData: data } }, 'deleteExamSubmissions'));
      dirty.current = false; setOpen(null);
      setSheetsVersion(value => value + 1);
    }, 'Eliminazione non riuscita.');
  }

  function sheetSaved() {
    setSheetsVersion(value => value + 1);
    onReload();
  }

  const all = buildRows(exam, sheets ?? []).filter(row => !scanId || row.sheet?.scanId === scanId);
  const sorted = [...all].sort(scanId
    ? (a, b) => a.sheet!.page - b.sheet!.page
    : (a, b) => ((a.submission?.code ?? a.sheet?.code ?? Infinity) - (b.submission?.code ?? b.sheet?.code ?? Infinity))
      || rowStudent(a, variants).name.localeCompare(rowStudent(b, variants).name, 'it') || (a.sheet?.page ?? 0) - (b.sheet?.page ?? 0));
  const rows = sorted.filter(row => matches(row, filter));
  const count = (value: Filter) => all.filter(row => matches(row, value)).length;
  const empty = exam.submissions.filter(item => !item.hasData);
  const withData = exam.submissions.length - empty.length;
  // Frecce: righe dell'elenco filtrato prima e dopo quella aperta, anche se questa non vi compare più.
  const current = sorted.find(row => row.id === open) ?? null;
  const position = current ? sorted.indexOf(current) : -1;
  const previous = current ? [...sorted.slice(0, position)].reverse().find(row => matches(row, filter)) ?? null : null;
  const following = current ? sorted.slice(position + 1).find(row => matches(row, filter)) ?? null : null;

  // Fogli in lettura: la scansione non è finita, e il server rifiuta le modifiche agli elaborati.
  const reading = (sheets ?? []).some(sheet => sheet.status === 'processing');
  const filters = (['all', 'review', 'error', 'empty', 'discarded'] as Filter[]).filter(value => value === 'all' || value === filter || count(value) > 0);
  return <>
    {!scanId && <div className="section-heading"><h2>Elaborati</h2>
      <div className="actions">
        {exam.tableId && !coded.length && exam.exercises.length > 0 && <button type="button" className="secondary" disabled={pending || reading} title="Compito a variante unica: un elaborato senza dati per ogni studente della tabella che non ne ha uno" onClick={fromTable}>Uno per ogni studente della tabella</button>}
        {empty.length > 0 && <button type="button" className="secondary danger" disabled={pending || reading} onClick={() => remove(empty.map(item => item.id), false)}>Elimina quelli senza dati</button>}
        {exam.exercises.length > 0 && <button type="button" className="secondary" disabled={pending || reading} onClick={() => coded.length ? setAdding(value => !value) : add()}>+ Elaborato</button>}
        {exam.tableId && withData > 0 && <button type="button" disabled={pending || reading} onClick={() => setRecording(true)}>Registra nella tabella…</button>}
      </div></div>}
    {!scanId && <p className="hint">Un elaborato è il compito svolto da uno studente: variante, studente, risposte e punti degli esercizi aperti. Nasce senza dati quando una variante diventa definitiva o qui, e riceve i dati dalla lettura ottica o dall'inserimento a mano. Nell'elenco compaiono anche i fogli scansionati senza elaborato, da rivedere. La tabella cambia soltanto con «Registra nella tabella».</p>}
    {adding && <form className="inline-form" onSubmit={add}>
      <label>Codice della variante<input value={addCode} onChange={event => setAddCode(event.target.value)} inputMode="numeric" required autoFocus /></label>
      <button disabled={pending || reading}>Aggiungi</button><button type="button" className="secondary" onClick={() => setAdding(false)}>Annulla</button>
      <small className="hint">Per esempio la fotocopia di un foglio data a un altro studente.</small>
    </form>}
    {reading && <p role="status" className="hint warning">Una scansione del compito è in lettura: elaborati, revisione dei fogli e registrazione nella tabella si potranno modificare quando la lettura sarà finita.</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="notice">{notice}</p>}
    {sheets === null && !error ? <p role="status">Caricamento…</p> : !all.length
      ? <p className="muted-text">{scanId ? 'Nessun foglio.' : coded.length ? 'Nessun elaborato. Quando distribuisci i fogli, rendi definitive le varianti stampate in «Varianti e stampa», oppure aggiungi gli elaborati a mano.' : exam.tableId ? 'Nessun elaborato. Creane uno per ogni studente della tabella, oppure aggiungili a mano.' : 'Nessun elaborato. Aggiungili a mano.'}</p>
      : <>
        <div className="toolbar" role="group" aria-label="Filtro">
          {filters.map(value => <button key={value} type="button" className={filter === value ? 'small' : 'secondary small'} aria-pressed={filter === value} onClick={() => setFilter(value)}>
            {FILTER_LABELS[value]} ({count(value)})</button>)}
          {!scanId && <small className="muted">{exam.submissions.length === 1 ? '1 elaborato' : `${exam.submissions.length} elaborati`}, {withData === 1 ? '1 con dati' : `${withData} con dati`}</small>}
        </div>
        {!rows.length ? <p className="muted-text">Nessuna riga con questo filtro.</p> : <div className="table-scroll"><table className="sheet scan-table submissions-table">
          <thead><tr>{scanId && <th>Pagina</th>}<th>Codice</th><th>Studente</th><th>Matricola</th>{withChoice && <><th>Risposte</th><th>Chiave</th><th>Punteggio</th></>}
            {openItems.map((item, index) => <th key={item.id} title={item.title}>Es. {exam.exercises.indexOf(item) + 1 || index + 1}</th>)}{!scanId && <th>Fonte</th>}<th>Stato</th></tr></thead>
          <tbody>{rows.map(row => {
            const student = rowStudent(row, variants);
            const points = new Map((row.submission?.points ?? []).map(entry => [entry.exerciseId, entry.value]));
            const answers = row.sheet ? row.sheet.answers : row.submission?.answers ?? null;
            const key = row.sheet ? row.sheet.key : row.submission?.key ?? null;
            const score = row.sheet ? row.sheet.score : row.submission?.score ?? null;
            const code = row.submission?.code ?? row.sheet?.code ?? null;
            return <tr key={row.id} className={`status-${row.status}${open === row.id ? ' open' : ''}`} onClick={() => show(row.id)}>
              {scanId && <td>{row.sheet!.page}</td>}
              <td className="code">{row.submission
                ? <button type="button" className="link-button" title="Apri il foglio della variante con le risposte date (PDF)"
                    onClick={event => { event.stopPropagation(); openSheet(row.submission!); }}>{code ?? 'foglio'}</button>
                : code ?? '—'}</td>
              <td>{student.name || <span className="muted">da identificare</span>}{student.match && <small className={student.review ? 'match match-review' : 'match'}> {student.match}</small>}</td>
              <td>{student.matricola}{student.update && <small className="match match-review" title="Dati indicati sul foglio: entrano nella tabella con «Registra nella tabella»"> da registrare</small>}</td>
              {withChoice && <><td><Answers answers={answers} answerKey={key} /></td><td className="key">{key ?? ''}</td><td className="score">{score ?? '—'}</td></>}
              {openItems.map(entry => <td key={entry.id}>{points.get(entry.id) ?? ''}</td>)}
              {!scanId && <td>{row.sheet ? <a href={scanHref(courseId, exam.id, row.sheet.scanId)} onClick={event => event.stopPropagation()}>pagina {row.sheet.page}</a> : row.submission?.hasData ? 'a mano' : ''}</td>}
              <td><button type="button" className="link-button" aria-haspopup="dialog">{STATUS_LABELS[row.status]}</button></td>
            </tr>;
          })}</tbody>
        </table></div>}
      </>}
    <p className="hint">Fai clic sul codice per aprire il foglio della variante con le risposte date: in verde le giuste, in rosso le sbagliate, cerchiata la giusta non data. Fai clic su una riga per aprirla: per i fogli scansionati vedi la scansione e rivedi risposte e, nei codici anonimi, studente; per gli elaborati senza foglio inserisci a mano studente, risposte e punti. Le frecce passano alle altre righe dell'elenco. Le lettere in verde sono giuste, in rosso sbagliate, in giallo da rivedere. Un foglio con un codice già elaborato, di una variante in bozza o sconosciuta resta da rivedere finché non scegli a quale elaborato appartiene.</p>
    {current && <Dialog large closeOnBackdrop onClose={() => show(null)} title={rowTitle(current)}
      actions={<div className="sheet-nav">
        {current.submission && <button type="button" className="secondary small" title="Foglio della variante con le risposte date, in una nuova scheda"
          onClick={() => openSheet(current.submission!)}>Foglio (PDF)</button>}
        {!scanId && current.submission && <button type="button" className="secondary small danger" disabled={pending || reading}
          onClick={() => remove([current.submission!.id], current.submission!.hasData)}>Elimina elaborato</button>}
        <button type="button" className="secondary small" disabled={!previous} onClick={() => previous && show(previous.id)}
          title={previous ? rowTitle(previous) : undefined}>‹ Precedente</button>
        <button type="button" className="secondary small" disabled={!following} onClick={() => following && show(following.id)}
          title={following ? rowTitle(following) : undefined}>Successivo ›</button>
      </div>}>
      {current.sheet
        ? <SheetReview key={[current.sheet.id, current.sheet.status, current.sheet.submissionId, current.sheet.reviewedAnswers, current.sheet.studentMatch, current.sheet.student?.rowId, JSON.stringify(current.sheet.newStudent), JSON.stringify(current.sheet.studentUpdate)].join('|')}
          sheet={current.sheet} tableId={exam.tableId} reading={reading} onSaved={sheetSaved} onDirty={onDirty} onClose={() => { dirty.current = false; setOpen(null); }} />
        : <SubmissionForm key={`${current.submission!.id}|${current.submission!.updatedAt}`} exam={exam} submission={current.submission!}
          variant={variants.get(current.submission!.variantId)} reading={reading} onChange={onChange} onClose={() => { dirty.current = false; setOpen(null); }} />}
    </Dialog>}
    {recording && <Dialog large title="Registra nella tabella" onClose={() => setRecording(false)}>
      <RecordPanel examId={exam.id} onRecorded={summary => { setRecording(false); setNotice(recordSummaryText(summary)); }} />
    </Dialog>}
  </>;
}
