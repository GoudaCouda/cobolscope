import { HighlightStyle, StreamLanguage, foldService, syntaxHighlighting } from "@codemirror/language";
import type { StringStream } from "@codemirror/language";
import type { Extension } from "@codemirror/state";
import { tags as t } from "@lezer/highlight";

const COBOL_KEYWORDS = new Set([
  "ACCEPT", "ACCESS", "ADD", "ADVANCING", "AFTER", "ALL", "ALPHABET", "ALPHABETIC",
  "ALPHABETIC-LOWER", "ALPHABETIC-UPPER", "ALPHANUMERIC", "ALPHANUMERIC-EDITED", "ALSO",
  "ALTER", "ALTERNATE", "AND", "ANY", "ARE", "AREA", "AREAS", "ASCENDING", "ASSIGN",
  "AT", "AUTHOR", "BEFORE", "BINARY", "BLANK", "BLOCK", "BY", "CALL", "CANCEL", "CH",
  "CHARACTER", "CHARACTERS", "CLASS", "CLOSE", "COBOL", "CODE", "CODE-SET", "COLLATING",
  "COLUMN", "COMMA", "COMMON", "COMMUNICATION", "COMP", "COMP-1", "COMP-2", "COMP-3",
  "COMP-4", "COMP-5", "COMPUTATIONAL", "COMPUTATIONAL-1", "COMPUTATIONAL-2",
  "COMPUTATIONAL-3", "COMPUTATIONAL-4", "COMPUTATIONAL-5", "COMPUTE", "CONFIGURATION",
  "CONTAINS", "CONTENT", "CONTINUE", "CONTROL", "CONTROLS", "CONVERTING", "COPY",
  "CORR", "CORRESPONDING", "COUNT", "CURRENCY", "DATA", "DATE", "DATE-COMPILED",
  "DATE-WRITTEN", "DAY", "DAY-OF-WEEK", "DE", "DEBUGGING", "DECIMAL-POINT",
  "DECLARATIVES", "DELETE", "DELIMITED", "DELIMITER", "DEPENDING", "DESCENDING",
  "DESTINATION", "DETAIL", "DISPLAY", "DIVIDE", "DIVISION", "DOWN", "DUPLICATES",
  "DYNAMIC", "EGI", "ELSE", "EMI", "ENABLE", "END", "END-ADD", "END-CALL", "END-COMPUTE",
  "END-DELETE", "END-DIVIDE", "END-EVALUATE", "END-EXEC", "END-IF", "END-MULTIPLY",
  "END-OF-PAGE", "END-PERFORM", "END-READ", "END-RECEIVE", "END-RETURN", "END-REWRITE",
  "END-SEARCH", "END-START", "END-STRING", "END-SUBTRACT", "END-UNSTRING", "END-WRITE",
  "ENTER", "ENVIRONMENT", "EOP", "EQUAL", "EQUALS", "ERROR", "ESI", "EVALUATE", "EVERY",
  "EXCEPTION", "EXEC", "EXIT", "EXTEND", "EXTERNAL", "FALSE", "FD", "FILE",
  "FILE-CONTROL", "FILLER", "FINAL", "FIRST", "FOOTING", "FOR", "FROM", "FUNCTION",
  "GENERATE", "GIVING", "GLOBAL", "GO", "GOBACK", "GREATER", "GROUP", "HEADING",
  "HIGH-VALUE", "HIGH-VALUES", "I-O", "I-O-CONTROL", "ID", "IDENTIFICATION", "IF",
  "IN", "INDEX", "INDEXED", "INDICATE", "INITIAL", "INITIALIZE", "INITIATE", "INPUT",
  "INPUT-OUTPUT", "INSPECT", "INSTALLATION", "INTO", "INVALID", "IS", "JUST",
  "JUSTIFIED", "KEY", "LABEL", "LAST", "LEADING", "LEFT", "LENGTH", "LESS", "LIMIT",
  "LIMITS", "LINAGE", "LINAGE-COUNTER", "LINE", "LINE-COUNTER", "LINES", "LINKAGE",
  "LOCAL-STORAGE", "LOCK", "LOW-VALUE", "LOW-VALUES", "MEMORY", "MERGE", "MESSAGE",
  "MODE", "MODULES", "MORE-LABELS", "MOVE", "MULTIPLE", "MULTIPLY", "NATIVE",
  "NEGATIVE", "NEXT", "NO", "NOT", "NULL", "NULLS", "NUMBER", "NUMERIC",
  "NUMERIC-EDITED", "OBJECT-COMPUTER", "OCCURS", "OF", "OFF", "OMITTED", "ON", "OPEN",
  "OPTIONAL", "OR", "ORDER", "ORGANIZATION", "OTHER", "OUTPUT", "OVERFLOW",
  "PACKED-DECIMAL", "PADDING", "PAGE", "PAGE-COUNTER", "PERFORM", "PF", "PH", "PIC",
  "PICTURE", "PLUS", "POINTER", "POSITION", "POSITIVE", "PRINTING", "PROCEDURE",
  "PROCEDURES", "PROCEED", "PROGRAM", "PROGRAM-ID", "PURGE", "QUEUE", "QUOTE",
  "QUOTES", "RANDOM", "RD", "READ", "READY", "RECEIVE", "RECORD", "RECORDS",
  "REDEFINES", "REEL", "REFERENCE", "REFERENCES", "RELATIVE", "RELEASE", "REMAINDER",
  "REMOVAL", "RENAMES", "REPLACE", "REPLACING", "REPORT", "REPORTING", "REPORTS",
  "RERUN", "RESERVE", "RESET", "RETURN", "RETURNING", "REVERSED", "REWIND", "REWRITE",
  "RF", "RH", "RIGHT", "ROUNDED", "RUN", "SAME", "SD", "SEARCH", "SECTION", "SECURITY",
  "SEGMENT", "SEGMENT-LIMIT", "SELECT", "SEND", "SENTENCE", "SEPARATE", "SEQUENCE",
  "SEQUENTIAL", "SET", "SIGN", "SIZE", "SORT", "SORT-MERGE", "SOURCE", "SOURCE-COMPUTER",
  "SPACE", "SPACES", "SPECIAL-NAMES", "SQL", "CICS", "STANDARD", "STANDARD-1",
  "STANDARD-2", "START", "STATUS", "STOP", "STRING", "SUB-QUEUE-1", "SUB-QUEUE-2",
  "SUB-QUEUE-3", "SUBTRACT", "SUM", "SUPPRESS", "SYMBOLIC", "SYNC", "SYNCHRONIZED",
  "TABLE", "TALLYING", "TAPE", "TERMINAL", "TERMINATE", "TEST", "TEXT", "THAN", "THEN",
  "THROUGH", "THRU", "TIME", "TIMES", "TO", "TOP", "TRACE", "TRAILING", "TRUE", "TYPE",
  "UNIT", "UNSTRING", "UNTIL", "UP", "UPON", "USAGE", "USE", "USING", "VALUE", "VALUES",
  "VARYING", "WHEN", "WITH", "WORDS", "WORKING-STORAGE", "WRITE", "ZERO", "ZEROES",
  "ZEROS",
]);

interface CobolStreamState {
  inPicClause: boolean;
  expectPicValue: boolean;
  fixedFormatLine: boolean;
}

function isFixedCommentLine(line: string): boolean {
  if (line.length < 7) return false;
  const ind = line[6];
  if (ind !== "*" && ind !== "/") return false;
  // Treat as fixed col-7 comment if col 1-6 look like sequence digits/spaces
  return /^[\dA-Za-z ]{6}$/.test(line.slice(0, 6));
}

export const cobolStreamLanguage = StreamLanguage.define<CobolStreamState>({
  name: "cobol",
  startState: () => ({
    inPicClause: false,
    expectPicValue: false,
    fixedFormatLine: false,
  }),
  token(stream: StringStream, state: CobolStreamState): string | null {
    if (stream.sol()) {
      state.inPicClause = false;
      state.expectPicValue = false;
      const line = stream.string;
      state.fixedFormatLine = /^\d{6}/.test(line) || /^ {6}[*\/Dd\- A-Za-z0-9]/.test(line);

      if (/^\s*\*>/i.test(line) || isFixedCommentLine(line)) {
        stream.skipToEnd();
        return "comment";
      }

      if (state.fixedFormatLine && line.length >= 6) {
        if (/^\d{6}/.test(line)) {
          for (let i = 0; i < 6; i++) stream.next();
          return "meta";
        }
        if (/^ {6}[Dd\-]/.test(line)) {
          for (let i = 0; i < 7; i++) stream.next();
          return "meta";
        }
      }
    }

    if (state.fixedFormatLine && stream.pos >= 72) {
      stream.skipToEnd();
      return "meta";
    }

    if (stream.eatSpace()) return null;

    if (stream.match("*>")) {
      stream.skipToEnd();
      return "comment";
    }

    const ch = stream.peek();
    if (ch === "'" || ch === '"') {
      const quote = stream.next();
      while (!stream.eol()) {
        const c = stream.next();
        if (c === quote) {
          if (stream.peek() === quote) {
            stream.next();
          } else {
            break;
          }
        }
      }
      return "string";
    }

    if (state.expectPicValue) {
      if (stream.match(/^IS\b/i)) {
        return "keyword";
      }
      if (stream.match(/^[A-Za-z9VvSsXxZzBbPp0+\-*$,./()]+(?=\s|\.(?:\s|$)|$)/)) {
        state.expectPicValue = false;
        state.inPicClause = false;
        return "typeName";
      }
      state.expectPicValue = false;
      state.inPicClause = false;
    }

    if (stream.match(/^[+-]?\d+(?:\.\d+)?(?=\s|\.(?:\s|$)|[,);]|$)/)) {
      return "number";
    }

    if (stream.match(/^[A-Za-z0-9][A-Za-z0-9_-]*/)) {
      const upper = stream.current().toUpperCase();
      if (upper === "PIC" || upper === "PICTURE") {
        state.inPicClause = true;
        state.expectPicValue = true;
        return "keyword";
      }
      if (COBOL_KEYWORDS.has(upper)) {
        return "keyword";
      }
      return "variableName";
    }

    stream.next();
    return "punctuation";
  },
  languageData: {
    commentTokens: { line: "*>" },
  },
});

type HeadingKind = "division" | "section" | "paragraph" | "record01";

function classifyHeading(lineText: string): HeadingKind | null {
  if (/^\s*\*>/i.test(lineText) || isFixedCommentLine(lineText)) return null;
  const code = lineText.length > 72 && /^\d{6}|^ {6}/.test(lineText) ? lineText.slice(6, 72) : lineText;
  const trimmed = code.trim();
  if (!trimmed) return null;
  if (/^[A-Za-z0-9-]+\s+DIVISION\.\s*$/i.test(trimmed)) return "division";
  if (/^[A-Za-z0-9-]+\s+SECTION(?:\s+\d+)?\.\s*$/i.test(trimmed)) return "section";
  if (/^01\s+[A-Za-z0-9_-]+/.test(trimmed)) return "record01";
  // Area A paragraph label (not indented far into Area B and not a keyword statement)
  const rawAfterSeq = lineText.length > 6 && /^[\d ]{6}/.test(lineText) ? lineText.slice(7, 72) : lineText;
  if (/^ {0,4}[A-Za-z0-9][A-Za-z0-9_-]*\.\s*$/.test(rawAfterSeq)) {
    const label = trimmed.slice(0, -1).toUpperCase();
    if (!COBOL_KEYWORDS.has(label)) return "paragraph";
  }
  return null;
}

const FOLD_RANK: Record<HeadingKind, number> = {
  division: 3,
  section: 2,
  paragraph: 1,
  record01: 1,
};

export const cobolFoldService = foldService.of((state, lineStart) => {
  const startLine = state.doc.lineAt(lineStart);
  const kind = classifyHeading(startLine.text);
  if (!kind) return null;

  const myRank = FOLD_RANK[kind];
  let endLineNum = startLine.number;
  for (let ln = startLine.number + 1; ln <= state.doc.lines; ln++) {
    const nextText = state.doc.line(ln).text;
    const nextKind = classifyHeading(nextText);
    if (nextKind && FOLD_RANK[nextKind] >= myRank) {
      break;
    }
    if (nextText.trim().length > 0) {
      endLineNum = ln;
    }
  }

  if (endLineNum <= startLine.number) return null;
  return {
    from: startLine.to,
    to: state.doc.line(endLineNum).to,
  };
});

export const cobolHighlightStyle = HighlightStyle.define([
  { tag: t.comment, color: "#64748b", fontStyle: "italic" },
  { tag: t.meta, color: "#94a3b8" },
  { tag: t.keyword, color: "#0056b3", fontWeight: "600" },
  { tag: t.typeName, color: "#0f766e", fontWeight: "600" },
  { tag: t.string, color: "#b45309" },
  { tag: t.number, color: "#4f46e5" },
  { tag: t.variableName, color: "#1e293b" },
  { tag: t.punctuation, color: "#64748b" },
]);

export function createCobolLanguageExtension(): Extension {
  return [
    cobolStreamLanguage,
    syntaxHighlighting(cobolHighlightStyle),
    cobolFoldService,
  ];
}
