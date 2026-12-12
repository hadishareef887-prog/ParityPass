>>SOURCE FORMAT IS FREE
*> =====================================================================
*> ParityPass Synthetic Fixture: INV-FEE.cbl
*> Purpose : Invoice Late-Fee Calculator (MIT License, Team Nexus)
*> Contract: STDIN "AMOUNT|DAYS|TIER" -> STDOUT "OK|FEE|TOTAL|RULE_TAG"
*>           or "ERR|INVALID_INPUT" with return-code 1
*> =====================================================================
IDENTIFICATION DIVISION.
PROGRAM-ID. INV-FEE.

DATA DIVISION.
WORKING-STORAGE SECTION.
01 WS-INPUT-LINE           PIC X(128) VALUE SPACES.
01 WS-PIPE-COUNT           PIC 9(4)   VALUE 0.
01 WS-AMT-STR              PIC X(40)  VALUE SPACES.
01 WS-DAYS-STR             PIC X(40)  VALUE SPACES.
01 WS-TIER-STR             PIC X(40)  VALUE SPACES.
01 WS-AMT-TRIM             PIC X(40)  VALUE SPACES.
01 WS-DAYS-TRIM            PIC X(40)  VALUE SPACES.
01 WS-TIER-TRIM            PIC X(40)  VALUE SPACES.
01 WS-AMT-RAW              PIC S9(9)V9(4) VALUE 0.
01 WS-DAYS-RAW             PIC S9(6)V9(4) VALUE 0.
01 WS-AMT                  PIC S9(7)V99 COMP-3 VALUE 0.
01 WS-DAYS                 PIC S9(4) COMP-3 VALUE 0.
01 WS-TIER                 PIC X(1) VALUE SPACE.
01 WS-FEE                  PIC S9(7)V99 COMP-3 VALUE 0.
01 WS-TOTAL                PIC S9(8)V99 COMP-3 VALUE 0.
01 WS-FEE-DISP             PIC Z(7)9.99.
01 WS-TOTAL-DISP           PIC Z(8)9.99.
01 WS-RULE-TAG             PIC X(16) VALUE "NONE".

PROCEDURE DIVISION.
MAIN-PARA.
    ACCEPT WS-INPUT-LINE FROM SYSIN
    INSPECT WS-INPUT-LINE TALLYING WS-PIPE-COUNT FOR ALL "|"
    IF WS-PIPE-COUNT NOT = 2
        DISPLAY "ERR|INVALID_INPUT"
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF

    UNSTRING WS-INPUT-LINE DELIMITED BY "|"
        INTO WS-AMT-STR
             WS-DAYS-STR
             WS-TIER-STR
    END-UNSTRING

    MOVE FUNCTION TRIM(WS-AMT-STR)  TO WS-AMT-TRIM
    MOVE FUNCTION TRIM(WS-DAYS-STR) TO WS-DAYS-TRIM
    MOVE FUNCTION TRIM(WS-TIER-STR) TO WS-TIER-TRIM

    *> R-01: Input Validation and Guard
    IF WS-AMT-TRIM = SPACES OR WS-DAYS-TRIM = SPACES OR WS-TIER-TRIM = SPACES
        DISPLAY "ERR|INVALID_INPUT"
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF

    IF FUNCTION TEST-NUMVAL(WS-AMT-TRIM) NOT = 0
        OR FUNCTION TEST-NUMVAL(WS-DAYS-TRIM) NOT = 0
        DISPLAY "ERR|INVALID_INPUT"
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF

    IF FUNCTION LENGTH(FUNCTION TRIM(WS-TIER-STR)) NOT = 1
        DISPLAY "ERR|INVALID_INPUT"
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF

    COMPUTE WS-AMT-RAW  = FUNCTION NUMVAL(WS-AMT-TRIM)
    COMPUTE WS-DAYS-RAW = FUNCTION NUMVAL(WS-DAYS-TRIM)
    MOVE WS-TIER-TRIM(1:1) TO WS-TIER

    IF WS-AMT-RAW <= 0 OR WS-AMT-RAW > 9999999.99
        DISPLAY "ERR|INVALID_INPUT"
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF

    IF WS-DAYS-RAW < 0 OR WS-DAYS-RAW > 9999
        OR WS-DAYS-RAW NOT = FUNCTION INTEGER(WS-DAYS-RAW)
        DISPLAY "ERR|INVALID_INPUT"
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF

    IF WS-TIER NOT = "S" AND WS-TIER NOT = "P" AND WS-TIER NOT = "E"
        DISPLAY "ERR|INVALID_INPUT"
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF

    COMPUTE WS-AMT ROUNDED = WS-AMT-RAW
    IF WS-AMT NOT = WS-AMT-RAW
        DISPLAY "ERR|INVALID_INPUT"
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF
    COMPUTE WS-DAYS = WS-DAYS-RAW

    MOVE 0 TO WS-FEE
    MOVE "NONE" TO WS-RULE-TAG

    *> R-02: Standard Late Fee (strictly greater than 30 days)
    IF WS-TIER = "S" AND WS-DAYS > 30
        COMPUTE WS-FEE ROUNDED = WS-AMT * 0.025
        MOVE "R02" TO WS-RULE-TAG
    END-IF

    *> R-03: Priority Late Fee (strictly greater than 45 days)
    IF WS-TIER = "P" AND WS-DAYS > 45
        COMPUTE WS-FEE ROUNDED = WS-AMT * 0.015
        MOVE "R03" TO WS-RULE-TAG
    END-IF

    *> R-04: Escalation Surcharge (> 90 days, non-exempt) & Cap
    IF WS-TIER NOT = "E" AND WS-DAYS > 90
        ADD 15.00 TO WS-FEE
        IF WS-RULE-TAG = "NONE"
            MOVE "R04" TO WS-RULE-TAG
        ELSE
            STRING FUNCTION TRIM(WS-RULE-TAG) "+R04"
                DELIMITED BY SIZE INTO WS-RULE-TAG
            END-STRING
        END-IF
    END-IF

    IF WS-FEE > WS-AMT
        MOVE WS-AMT TO WS-FEE
    END-IF

    *> R-05: Canonical Output Format
    COMPUTE WS-TOTAL = WS-AMT + WS-FEE
    MOVE WS-FEE TO WS-FEE-DISP
    MOVE WS-TOTAL TO WS-TOTAL-DISP

    DISPLAY "OK|"
        FUNCTION TRIM(WS-FEE-DISP) "|"
        FUNCTION TRIM(WS-TOTAL-DISP) "|"
        FUNCTION TRIM(WS-RULE-TAG)

    MOVE 0 TO RETURN-CODE
    STOP RUN.

*> NOTE ON UNSUPPORTED CONSTRUCTS:
*> External mainframe/DB interfaces (e.g., EXEC SQL ... END-EXEC,
*> CICS commands, or external CALL subprograms) are outside local
*> batch differential execution. When present in user-supplied COBOL,
*> ParityPass's Rule Ledger flags them explicitly under unsupported_constructs.
