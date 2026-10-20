//BILLCL01 JOB (ACCT101,PROD),'BILLING-CYCLE-01',
//             CLASS=A,
//             MSGCLASS=X,
//             NOTIFY=&SYSUID
//* ===================================================================
//* JOB: BILLCL01 (3 Steps - Daily Utility & Account Billing Cycle)
//* Tests: Multi-line PARMs, Comments, Concatenations, Cond execution
//* ===================================================================
//JOBLIB   DD DISP=SHR,DSN=SYS1.LINKLIB
//         DD DISP=SHR,DSN=FIN.PROD.LOADLIB
//*
//* Step 1: Pre-allocation & scratch workspace prep
//S01INIT  EXEC PGM=IEFBR14
//DELOLD   DD DSN=FIN.DAILY.EXTRACT.TEMP,
//            DISP=(MOD,DELETE),
//            SPACE=(TRK,(1,1))
//SORTWK01 DD DSN=&&SWK01,DISP=(NEW,DELETE),
//            SPACE=(CYL,(5,2))
//*
//* Step 2: Main Account Extraction & Invoicing
//S02BILL  EXEC PGM=INQCUST,
// parm = 'MODE=BATCH,CYCLE=DAILY,REGION=NORTH,
//* Embedded audit comment checking continuation logic
//        ACCOUNT-AUDIT=FULL'
//STEPLIB  DD DISP=SHR,DSN=FIN.PROD.LOADLIB
//         DD DISP=SHR,DSN=FIN.TEST.LOADLIB
//CUSTIN   DD DISP=SHR,DSN=BANK.PROD.CUSTOMER.VSAM
//EXTRACT  DD DSN=FIN.DAILY.EXTRACT.TEMP,
//            DISP=(NEW,CATLG,DELETE),
//            UNIT=SYSDA,
//            SPACE=(CYL,(10,5),RLSE)
//REPORT   DD SYSOUT=*
//SYSIN    DD *
OPTION=STRICT_CHECK
MAX_RECORDS=50000
/*
//*
//* Step 3: Archive creation
//S03ARCH  EXEC PGM=UPDACC,COND=(4,LT,S02BILL)
//ACCTIN   DD DSN=FIN.DAILY.EXTRACT.TEMP,DISP=SHR
//ARCHOUT  DD DSN=FIN.PROD.BILLING.ARCHIVE(+1),
//            DISP=(NEW,CATLG,DELETE),
//            UNIT=TAPE
//AUDITLOG DD SYSOUT=A
