       IDENTIFICATION DIVISION.
       PROGRAM-ID. SECTION-DISPATCH.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-CHOICE PIC 9.
       PROCEDURE DIVISION.
       MAIN-SEC SECTION.
           DISPLAY WS-CHOICE.
       MAIN-PARA.
           PERFORM WORK-SEC
           GO TO CHOICE-A
                 CHOICE-B
                 DEPENDING ON WS-CHOICE.
       FALLBACK.
           STOP RUN.
       WORK-SEC SECTION.
       WORK-PARA.
           MOVE 1 TO WS-CHOICE.
       CHOICE-A.
           GOBACK.
       CHOICE-B.
           STOP RUN.
       EMPTY-SEC SECTION.
