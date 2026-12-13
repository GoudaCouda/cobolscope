       IDENTIFICATION DIVISION.
       PROGRAM-ID. QUALIFIED-FLOW.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 LEFT-REC.
           05 WS-CODE PIC 9.
               88 WS-READY VALUE 1.
       01 RIGHT-REC.
           05 WS-CODE PIC 9.
       PROCEDURE DIVISION.
       MAIN-PARA.
           MOVE WS-CODE OF LEFT-REC TO WS-CODE OF RIGHT-REC
           IF WS-CODE OF RIGHT-REC = 1
               IF WS-READY OF LEFT-REC
                   PERFORM LOG-PARA
               ELSE
                   DISPLAY WS-CODE IN LEFT-REC
               END-IF
           ELSE
               GO TO DONE-PARA
           END-IF
           GO TO DONE-PARA.
       LOG-PARA.
           DISPLAY WS-CODE OF LEFT-REC.
       DONE-PARA.
           STOP RUN.
