       IDENTIFICATION DIVISION.
       PROGRAM-ID. NATIVE-SLICE.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-GROUP.
           05 WS-CHILD PIC X.
           COPY SAMPLE.
       01 WS-TEXT PIC X(5).
       PROCEDURE DIVISION.
       MAIN-PARA.
           MOVE 42 TO WS-N
           PERFORM SUB-PARA
           STOP RUN.
       SUB-PARA.
           DISPLAY WS-N ' TEST'
           GOBACK.
