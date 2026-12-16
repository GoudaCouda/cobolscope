       IDENTIFICATION DIVISION.
       PROGRAM-ID. RECIO.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT IN-FILE ASSIGN TO 'in.dat'.
           SELECT OUT-FILE ASSIGN TO 'out.dat'.
           SELECT LOG-FILE ASSIGN TO 'log.dat'.
       DATA DIVISION.
       FILE SECTION.
       FD  IN-FILE.
       01  IN-BUF PIC X(10).
       FD  OUT-FILE.
       01  OUT-BUF PIC X(10).
       FD  LOG-FILE.
       01  LOG-LINE.
           05 LOG-TEXT PIC X(10).
       WORKING-STORAGE SECTION.
       01  DETAIL-REC.
           05 CAT-CODE PIC X VALUE 'a'.
              88 MATCHED VALUE 'a' THRU 'c' 'z'.
           05 AMOUNT-DUE PIC S9(5) COMP-3.
           05 ITEM-LIST OCCURS 2 TIMES.
              10 ITEM-NUM PIC 99.
           05 FILLER PIC XX.
       01  REPORT-REC.
           05 CONTENT-A PIC X(10).
           05 CONTENT-B REDEFINES CONTENT-A PIC 9(10).
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN INPUT IN-FILE OUTPUT OUT-FILE LOG-FILE
           READ IN-FILE INTO DETAIL-REC
               NOT AT END
                   MOVE DETAIL-REC TO REPORT-REC
                   WRITE OUT-BUF FROM REPORT-REC
           END-READ
           CLOSE IN-FILE OUT-FILE LOG-FILE
           STOP RUN.
