>>SOURCE FORMAT IS FREE
*> =====================================================================
*> ParityPass Synthetic Guard Example: LEDGER-CICS.cbl
*> Purpose : Demonstrates how Whole Workspace scanning safely detects and
*>           guards external COPY, EXEC SQL, EXEC CICS & CALL statements
*>           rather than falsely claiming local differential execution.
*> =====================================================================
IDENTIFICATION DIVISION.
PROGRAM-ID. LEDGER-CICS.

DATA DIVISION.
WORKING-STORAGE SECTION.
COPY AUDIT-HEADER.
01 WS-ACCT-ID              PIC X(12) VALUE SPACES.
01 WS-TX-AMT               PIC S9(9)V99 COMP-3 VALUE 0.
01 WS-STATUS               PIC X(4) VALUE SPACES.

PROCEDURE DIVISION.
MAIN-CICS-ENTRY.
    EXEC CICS RECEIVE INTO(WS-ACCT-ID) LENGTH(12) END-EXEC
    EXEC SQL
        SELECT BALANCE INTO :WS-TX-AMT
        FROM ACCOUNT_LEDGER
        WHERE ACCT_ID = :WS-ACCT-ID
    END-EXEC
    CALL "AUDITLOG" USING WS-AUDIT-HEADER WS-ACCT-ID
    DISPLAY "GUARDED|EXTERNAL_RUNTIME_REQUIRED"
    STOP RUN.
