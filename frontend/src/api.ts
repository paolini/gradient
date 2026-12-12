export type Course = { id: string; name: string; academicYear: string; degreeProgram: string | null };
export type CourseTeacher = { userId: string; name: string; email: string; provider: string; me: boolean; since: string };
export type CourseInvitation = { id: string; createdAt: string; expiresAt: string; createdBy: string | null };
export type CourseTable = { id: string; courseId: string; name: string; date: string | null; location: string | null };
export type Cell = { columnId: string; display: string; flag: boolean | null; gradeBase: string | null; gradeModifier: string; text: string | null };
export type StudentRow = { id: string; tableId: string; matricola: string | null; firstName: string; lastName: string; email: string | null; dsa: boolean; dis: boolean; cells: Cell[] };
export type ColumnKind = 'MATRICOLA' | 'LAST_NAME' | 'FIRST_NAME' | 'EMAIL' | 'DSA' | 'DIS' | 'FLAG' | 'GRADE' | 'NUMBER' | 'TEXT' | 'CODE';
export type GradeScale = { maximum: string | null; allowAboveMaximum: boolean; allowNegative: boolean; passThreshold: string | null; modifiers: string[] };
export type FormulaNode = { column: string | null; number: string | null; boolean: boolean | null; text: string | null; function: string | null; args: number[] };
export type Formula = { root: number; nodes: FormulaNode[] };
export type FormulaValueType = 'NUMBER' | 'BOOLEAN' | 'TEXT' | 'ANY' | 'SAME';
export type FormulaFunction = {
  key: string; label: string; description: string; minArgs: number; maxArgs: number | null; argLabels: string[];
  argTypes: FormulaValueType[]; resultType: FormulaValueType;
};
export type FormulaPreview = { values: { rowId: string; display: string | null }[]; error: string | null; matchCount: number | null };
export type TableColumn = { id: string; tableId: string; kind: ColumnKind; name: string; grade: GradeScale | null; formula: Formula | null };
export type RowSort = { columnId: string; descending: boolean };
export type ExerciseKind = 'CHOICE' | 'OPEN';
export type ExamTemplate = 'A4' | 'A3';
export type ExerciseVariant = { text: string; options: string[]; correct: number | null; solution: string | null };
export type Exercise = { id: string; revisionId: string; courseId: string | null; title: string; kind: ExerciseKind; points: string | null; createdAt: string; updatedAt: string; variants: ExerciseVariant[] };
export type ExerciseRevision = { id: string; parentId: string | null; author: string | null; createdAt: string; title: string; kind: ExerciseKind; points: string | null; variants: ExerciseVariant[]; exams: { examId: string; courseId: string; title: string }[] };
export type ExerciseSummary = { id: string; title: string; kind: ExerciseKind; points: string | null; updatedAt: string; variantCount: number };
export type TypstIssue = { field: string; message: string; line: number | null; column: number | null };
export type TypstPreview = { pages: string[]; errors: TypstIssue[] };
export type TableView = {
  id: string | null; name: string; active: boolean; columnOrder: string[]; hiddenColumns: string[]; uncoloredColumns: string[]; rowSort: RowSort[];
  filter: Formula | null; matchingRows: string[] | null;
};
export type CsvMapping = { matricola: number | null; lastName: number | null; firstName: number | null; email: number | null; dsa: number | null; dis: number | null };
export type CsvIssue = { row: number | null; field: string; message: string };
export type CsvPreview = { headers: string[]; mapping: CsvMapping; totalRows: number; rows: Omit<StudentRow, 'id' | 'tableId'>[]; errors: CsvIssue[]; warnings: CsvIssue[]; delimiter: string; headerRow: number };
export type CsvMerge = { addedCount: number; updatedCount: number; unchangedCount: number; absentCount: number; updates: { matricola: string; lastName: string; firstName: string; changes: { field: string; oldValue: string | null; newValue: string | null }[] }[] };
export type ExamExercise = { id: string; sourceId: string | null; courseSourceId: string | null; revisionId: string; newerCount: number; title: string; kind: ExerciseKind; points: string | null; fixedOptions: boolean; variants: ExerciseVariant[] };
export type ExamSheetItem = { exerciseId: string; variant: number; options: number[] };
export type ExamCode = { id: string; code: number; personal: boolean; matricola: string | null; firstName: string | null; lastName: string | null; key: string; layout: ExamSheetItem[] };
export type Exam = { id: string; courseId: string; title: string; pointsCorrect: string; pointsWrong: string; pointsBlank: string; header: string; date: string | null; durationMinutes: number | null; complementCorrection: boolean; template: ExamTemplate; answersToken: string | null; answersEnabled: boolean; tableId: string | null; createdAt: string; updatedAt: string; exercises: ExamExercise[]; codes: ExamCode[] };
export type ExamSummary = { id: string; title: string; updatedAt: string; exerciseCount: number; codeCount: number };
export type ScanStatus = 'queued' | 'running' | 'done' | 'failed' | 'interrupted';
export type ScanQuestion = { status: string; levels: number[] };
export type ScanSheet = { id: string; page: number; code: number | null; status: 'ok' | 'review' | 'reviewed' | 'error'; answersToReview: boolean; studentToConfirm: boolean; readAnswers: string | null; reviewedAnswers: string | null; answers: string | null; key: string | null; score: string | null; lastName: string | null; firstName: string | null; matricola: string | null; personal: boolean; warnings: string[]; error: string | null; questions: ScanQuestion[]; student: ScanStudent | null; studentMatch: 'auto' | 'review' | 'manual' | 'new' | null; matchMargin: number | null; handwriting: { lastName: string; firstName: string; matricola: string } | null; newStudent: { matricola: string | null; lastName: string; firstName: string } | null; studentUpdate: { matricola: string | null; lastName: string; firstName: string } | null };
export type ScanRecordField = 'CODE' | 'ANSWERS' | 'KEY' | 'SCORE' | 'CORRECT' | 'WRONG' | 'BLANK';
export type ScanRecordColumn = { field: ScanRecordField; label: string; kind: 'CODE' | 'GRADE' | 'NUMBER'; columnId: string | null; newName: string | null };
export type ScanRecordValue = { field: ScanRecordField; value: string; current: string | null; status: 'new' | 'same' | 'different' };
export type ScanRecordEntry = { sheetId: string; page: number; code: number; rowId: string | null; matricola: string | null; lastName: string; firstName: string; values: ScanRecordValue[]; studentChanges: { field: 'matricola' | 'lastName' | 'firstName'; current: string | null; value: string | null }[] };
export type ScanRecordPreview = { tableId: string; columns: ScanRecordColumn[]; entries: ScanRecordEntry[]; skipped: { sheetId: string; page: number; code: number | null; reason: string }[] };
export type ScanRecordSummary = { written: number; overwritten: number; kept: number; addedStudents: number; createdColumns: number; skipped: number; updatedStudents: number };
export type ScanStudent = { rowId: string; matricola: string | null; lastName: string; firstName: string };
export type ExamScan = { id: string; examId: string; filename: string; status: ScanStatus; tableId: string | null; pagesTotal: number | null; pagesDone: number; error: string | null; createdAt: string; sheetCount: number; reviewCount: number; errorCount: number; sheets: ScanSheet[] | null };
export type ApiToken = { id: string; name: string; readOnly: boolean; createdAt: string; expiresAt: string | null; lastUsedAt: string | null };
type FieldError = { field: string; code: string; message: string };
export type MutationResult<T> = T & { errors: FieldError[] };

export async function graphql<T>(query: string, variables: Record<string, unknown> = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch('/graphql', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Gradient-Request': '1' },
      body: JSON.stringify({ query, variables }),
    });
  } catch {
    throw new Error('Backend non raggiungibile. Verifica che sia avviato.');
  }
  if (response.status === 401) {
    window.dispatchEvent(new Event('gradient-session-expired'));
    throw new Error('Sessione scaduta. Accedi nuovamente.');
  }
  if (!response.ok) throw new Error(`Il backend ha risposto con errore HTTP ${response.status}.`);
  const body = await response.json();
  if (body.errors?.length) throw new Error(body.errors.map((error: { message: string }) => error.message).join(' '));
  if (!body.data) throw new Error('Risposta del backend non valida.');
  return body.data as T;
}

const ROW = 'id tableId matricola firstName lastName email dsa dis cells { columnId display flag gradeBase gradeModifier text }';
const COLUMN = 'id tableId kind name grade { maximum allowAboveMaximum allowNegative passThreshold modifiers } formula { root nodes { column number boolean text function args } }';
const VIEW = 'id name active columnOrder hiddenColumns uncoloredColumns rowSort { columnId descending } filter { root nodes { column number boolean text function args } } matchingRows';
const API_TOKEN = 'id name readOnly createdAt expiresAt lastUsedAt';
const SCAN = 'id examId filename status tableId pagesTotal pagesDone error createdAt sheetCount reviewCount errorCount';
const SCAN_SHEET = 'id page code status answersToReview studentToConfirm readAnswers reviewedAnswers answers key score lastName firstName matricola personal warnings error questions { status levels } student { rowId matricola lastName firstName } studentMatch matchMargin handwriting { lastName firstName matricola } newStudent { matricola lastName firstName } studentUpdate { matricola lastName firstName }';
const EXERCISE = 'id revisionId courseId title kind points createdAt updatedAt variants { text options correct solution }';
const REVISION = 'id parentId author createdAt title kind points variants { text options correct solution } exams { examId courseId title }';
const EXAM = 'id courseId title pointsCorrect pointsWrong pointsBlank header date durationMinutes complementCorrection template answersToken answersEnabled tableId createdAt updatedAt exercises { id sourceId courseSourceId revisionId newerCount title kind points fixedOptions variants { text options correct solution } } codes { id code personal matricola firstName lastName key layout { exerciseId variant options } }';

export const operations = {
  courses: 'query Courses { courses { id name academicYear degreeProgram } }',
  tables: 'query Tables($courseId: ID!) { courseTables(courseId: $courseId) { id courseId name date location } }',
  tableRows: `query TableRows($tableId: ID!) { studentRows(tableId: $tableId) { ${ROW} } }`,
  tableData: `query TableData($tableId: ID!) { tableColumns(tableId: $tableId) { ${COLUMN} } studentRows(tableId: $tableId) { ${ROW} } tableViews(tableId: $tableId) { ${VIEW} } }`,
  createCourse: 'mutation CreateCourse($input: CreateCourseInput!) { createCourse(input: $input) { course { id name academicYear degreeProgram } errors { field code message } } }',
  createTable: 'mutation CreateTable($input: CreateTableInput!) { createTable(input: $input) { table { id courseId name date location } errors { field code message } } }',
  courseNotes: 'query CourseNotes($courseId: ID!) { courseNotes(courseId: $courseId) }',
  updateCourseNotes: 'mutation UpdateCourseNotes($courseId: ID!, $notes: String!) { updateCourseNotes(courseId: $courseId, notes: $notes) { notes errors { field code message } } }',
  courseTeachers: 'query CourseTeachers($courseId: ID!) { courseTeachers(courseId: $courseId) { userId name email provider me since } courseInvitations(courseId: $courseId) { id createdAt expiresAt createdBy } }',
  invitationPreview: 'query InvitationPreview($token: String!) { invitationPreview(token: $token) { course { id name academicYear degreeProgram } alreadyTeacher } }',
  createCourseInvitation: 'mutation CreateCourseInvitation($courseId: ID!) { createCourseInvitation(courseId: $courseId) { token invitation { id createdAt expiresAt createdBy } errors { field code message } } }',
  revokeCourseInvitation: 'mutation RevokeCourseInvitation($id: ID!) { revokeCourseInvitation(id: $id) { invitation { id } errors { field code message } } }',
  acceptCourseInvitation: 'mutation AcceptCourseInvitation($token: String!) { acceptCourseInvitation(token: $token) { course { id } errors { field code message } } }',
  leaveCourse: 'mutation LeaveCourse($courseId: ID!) { leaveCourse(courseId: $courseId) { course { id } errors { field code message } } }',
  deleteCourse: 'mutation DeleteCourse($id: ID!) { deleteCourse(id: $id) { course { id } errors { field code message } } }',
  deleteTable: 'mutation DeleteTable($id: ID!) { deleteTable(id: $id) { table { id } errors { field code message } } }',
  addStudent: `mutation AddStudent($input: AddStudentInput!) { addStudent(input: $input) { row { ${ROW} } errors { field code message } } }`,
  deleteStudents: 'mutation DeleteStudents($input: DeleteStudentsInput!) { deleteStudents(input: $input) { deletedIds errors { field code message } } }',
  setCells: `mutation SetCells($input: SetCellsInput!) { setCells(input: $input) { rows { ${ROW} } errors { field code message } } }`,
  setCell: `mutation SetCell($input: SetCellInput!) { setCell(input: $input) { row { ${ROW} } errors { field code message } } }`,
  addColumn: `mutation AddColumn($input: AddColumnInput!) { addColumn(input: $input) { column { ${COLUMN} } errors { field code message } } }`,
  updateColumn: `mutation UpdateColumn($input: UpdateColumnInput!) { updateColumn(input: $input) { column { ${COLUMN} } errors { field code message } } }`,
  deleteColumn: `mutation DeleteColumn($columnId: ID!) { deleteColumn(columnId: $columnId) { column { id } errors { field code message } } }`,
  saveTableView: `mutation SaveTableView($input: SaveViewInput!) { saveTableView(input: $input) { view { ${VIEW} } errors { field code message } } }`,
  selectTableView: `mutation SelectTableView($viewId: ID!) { selectTableView(viewId: $viewId) { view { ${VIEW} } errors { field code message } } }`,
  deleteTableView: `mutation DeleteTableView($viewId: ID!) { deleteTableView(viewId: $viewId) { views { ${VIEW} } errors { field code message } } }`,
  exercises: 'query Exercises($search: String, $kind: ExerciseKind, $courseId: ID) { exercises(search: $search, kind: $kind, courseId: $courseId) { id title kind points updatedAt variantCount } }',
  exercise: `query Exercise($id: ID!) { exercise(id: $id) { ${EXERCISE} } }`,
  exerciseHistory: `query ExerciseHistory($id: ID!) { exerciseHistory(id: $id) { ${REVISION} } }`,
  examExerciseRevisions: `query ExamExerciseRevisions($id: ID!) { examExerciseRevisions(id: $id) { ${REVISION} } }`,
  exercisePreview: 'query ExercisePreview($variant: ExerciseVariantInput!) { exercisePreview(variant: $variant) { pages errors { field message line column } } }',
  saveExercise: `mutation SaveExercise($input: SaveExerciseInput!) { saveExercise(input: $input) { exercise { ${EXERCISE} } errors { field code message } } }`,
  linkExercise: `mutation LinkExercise($input: LinkExerciseInput!) { linkExercise(input: $input) { exercise { ${EXERCISE} } errors { field code message } } }`,
  deleteExercise: 'mutation DeleteExercise($id: ID!) { deleteExercise(id: $id) { errors { field code message } } }',
  previewCsv: 'mutation PreviewCsv($input: PreviewCsvInput!) { previewCsv(input: $input) { headers mapping { matricola lastName firstName email dsa dis } totalRows rows { matricola firstName lastName email dsa dis } errors { row field message } warnings { row field message } delimiter headerRow } }',
  previewCsvIntoTable: 'mutation PreviewCsvIntoTable($tableId: ID!, $input: PreviewCsvInput!) { previewCsvIntoTable(tableId: $tableId, input: $input) { preview { headers mapping { matricola lastName firstName email dsa dis } totalRows rows { matricola firstName lastName email dsa dis } errors { row field message } warnings { row field message } delimiter headerRow } merge { addedCount updatedCount unchangedCount absentCount updates { matricola lastName firstName changes { field oldValue newValue } } } } }',
  importCsvIntoTable: 'mutation ImportCsvIntoTable($input: ImportCsvIntoTableInput!) { importCsvIntoTable(input: $input) { merge { addedCount updatedCount unchangedCount absentCount updates { matricola lastName firstName changes { field oldValue newValue } } } errors { row field message } warnings { row field message } } }',
  exams: 'query Exams($courseId: ID!) { exams(courseId: $courseId) { id title updatedAt exerciseCount codeCount } }',
  exam: `query Exam($id: ID!) { exam(id: $id) { ${EXAM} } }`,
  createExam: `mutation CreateExam($input: CreateExamInput!) { createExam(input: $input) { exam { ${EXAM} } errors { field code message } } }`,
  updateExam: `mutation UpdateExam($input: UpdateExamInput!) { updateExam(input: $input) { exam { ${EXAM} } errors { field code message } } }`,
  deleteExam: 'mutation DeleteExam($id: ID!) { deleteExam(id: $id) { errors { field code message } } }',
  addExamExercises: `mutation AddExamExercises($input: AddExamExercisesInput!) { addExamExercises(input: $input) { exam { ${EXAM} } errors { field code message } } }`,
  updateExamExercise: `mutation UpdateExamExercise($input: UpdateExamExerciseInput!) { updateExamExercise(input: $input) { exam { ${EXAM} } errors { field code message } } }`,
  reviseExamExercise: `mutation ReviseExamExercise($input: ReviseExamExerciseInput!) { reviseExamExercise(input: $input) { exam { ${EXAM} } errors { field code message } } }`,
  removeExamExercise: `mutation RemoveExamExercise($id: ID!) { removeExamExercise(id: $id) { exam { ${EXAM} } errors { field code message } } }`,
  reorderExamExercises: `mutation ReorderExamExercises($input: ReorderExamExercisesInput!) { reorderExamExercises(input: $input) { exam { ${EXAM} } errors { field code message } } }`,
  generateExamCodes: `mutation GenerateExamCodes($input: GenerateExamCodesInput!) { generateExamCodes(input: $input) { createdCount warnings exam { ${EXAM} } errors { field code message } } }`,
  createExamAnswersLink: `mutation CreateExamAnswersLink($examId: ID!) { createExamAnswersLink(examId: $examId) { exam { ${EXAM} } errors { field code message } } }`,
  deleteExamAnswersLink: `mutation DeleteExamAnswersLink($examId: ID!) { deleteExamAnswersLink(examId: $examId) { exam { ${EXAM} } errors { field code message } } }`,
  setExamAnswersLink: `mutation SetExamAnswersLink($examId: ID!, $enabled: Boolean!) { setExamAnswersLink(examId: $examId, enabled: $enabled) { exam { ${EXAM} } errors { field code message } } }`,
  deleteExamCodes: `mutation DeleteExamCodes($examId: ID!) { deleteExamCodes(examId: $examId) { exam { ${EXAM} } errors { field code message } } }`,
  examScans: `query ExamScans($examId: ID!) { examScans(examId: $examId) { ${SCAN} } }`,
  examScan: `query ExamScan($id: ID!) { examScan(id: $id) { ${SCAN} sheets { ${SCAN_SHEET} } } }`,
  scanSheetImage: 'query ScanSheetImage($id: ID!) { scanSheetImage(id: $id) }',
  scanSheetHeaderImage: 'query ScanSheetHeaderImage($id: ID!) { scanSheetHeaderImage(id: $id) }',
  scanRecordPreview: 'query ScanRecordPreview($scanId: ID!, $columns: [ScanRecordColumnInput!]) { scanRecordPreview(scanId: $scanId, columns: $columns) { tableId columns { field label kind columnId newName } entries { sheetId page code rowId matricola lastName firstName studentChanges { field current value } values { field value current status } } skipped { sheetId page code reason } } }',
  recordColumns: 'query RecordColumns($tableId: ID!) { tableColumns(tableId: $tableId) { id name kind formula { root } } }',
  formulaFunctions: '{ formulaFunctions { key label description minArgs maxArgs argLabels argTypes resultType } }',
  formulaPreview: 'query FormulaPreview($tableId: ID!, $formula: FormulaInput!, $rowIds: [ID!]!, $columnId: ID, $type: FormulaValueType!) { formulaPreview(tableId: $tableId, formula: $formula, rowIds: $rowIds, columnId: $columnId, type: $type) { values { rowId display } error matchCount } }',
  recordScanResults: 'mutation RecordScanResults($input: RecordScanResultsInput!) { recordScanResults(input: $input) { summary { written overwritten kept addedStudents createdColumns skipped updatedStudents } errors { field code message } } }',
  scanStudents: 'query ScanStudents($tableId: ID!) { studentRows(tableId: $tableId) { id matricola lastName firstName } }',
  assignScanSheetStudent: `mutation AssignScanSheetStudent($input: AssignScanSheetStudentInput!) { assignScanSheetStudent(input: $input) { scan { ${SCAN} sheets { ${SCAN_SHEET} } } errors { field code message } } }`,
  confirmScanSheet: `mutation ConfirmScanSheet($input: ConfirmScanSheetInput!) { confirmScanSheet(input: $input) { scan { ${SCAN} sheets { ${SCAN_SHEET} } } errors { field code message } } }`,
  reviewScanSheet: `mutation ReviewScanSheet($input: ReviewScanSheetInput!) { reviewScanSheet(input: $input) { scan { ${SCAN} sheets { ${SCAN_SHEET} } } errors { field code message } } }`,
  deleteExamScan: 'mutation DeleteExamScan($id: ID!) { deleteExamScan(id: $id) { errors { field code message } } }',
  apiTokens: `query ApiTokens { apiTokens { ${API_TOKEN} } }`,
  createApiToken: `mutation CreateApiToken($input: CreateApiTokenInput!) { createApiToken(input: $input) { token { ${API_TOKEN} } secret errors { field code message } } }`,
  revokeApiToken: 'mutation RevokeApiToken($id: ID!) { revokeApiToken(id: $id) { errors { field code message } } }',
  importCsv: 'mutation ImportCsv($input: ImportCsvInput!) { importCsvTable(input: $input) { table { id courseId name date location } importedCount errors { row field message } warnings { row field message } } }',
};

export function requireSuccess<T>(result: MutationResult<T>): T {
  if (result.errors.length) throw new Error(result.errors.map(error => error.message).join(' '));
  return result;
}
