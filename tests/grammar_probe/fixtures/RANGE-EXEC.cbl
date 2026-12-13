       IDENTIFICATION DIVISION.
       PROGRAM-ID. RANGE-EXEC.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-ID PIC 9(4).
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM FIRST-PARA THRU LAST-PARA
           GOBACK.
       FIRST-PARA.
           EXEC SQL
               SELECT ID INTO :WS-ID FROM INVENTORY
           END-EXEC.
       MIDDLE-PARA.
           IF WS-ID = 0
               EXEC CICS SYNCPOINT END-EXEC
           END-IF.
       LAST-PARA.
           EXEC SQLIMS
               DLI GU USING PCB(DB-PCB)
           END-EXEC.
