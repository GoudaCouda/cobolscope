import io.proleap.cobol.asg.metamodel.call.Call;
import io.proleap.cobol.asg.metamodel.call.DataDescriptionEntryCall;
import io.proleap.cobol.asg.metamodel.call.TableCall;
import io.proleap.cobol.asg.metamodel.data.datadescription.DataDescriptionEntry;
import io.proleap.cobol.asg.metamodel.procedure.Statement;
import io.proleap.cobol.asg.metamodel.procedure.accept.AcceptStatement;
import io.proleap.cobol.asg.metamodel.procedure.add.AddCorrespondingStatement;
import io.proleap.cobol.asg.metamodel.procedure.add.AddStatement;
import io.proleap.cobol.asg.metamodel.procedure.add.AddToGivingStatement;
import io.proleap.cobol.asg.metamodel.procedure.add.AddToStatement;
import io.proleap.cobol.asg.metamodel.procedure.add.From;
import io.proleap.cobol.asg.metamodel.procedure.add.To;
import io.proleap.cobol.asg.metamodel.procedure.add.ToGiving;
import io.proleap.cobol.asg.metamodel.procedure.call.CallStatement;
import io.proleap.cobol.asg.metamodel.procedure.close.CloseStatement;
import io.proleap.cobol.asg.metamodel.procedure.compute.ComputeStatement;
import io.proleap.cobol.asg.metamodel.procedure.delete.DeleteStatement;
import io.proleap.cobol.asg.metamodel.procedure.display.DisplayStatement;
import io.proleap.cobol.asg.metamodel.procedure.divide.DivideByGivingStatement;
import io.proleap.cobol.asg.metamodel.procedure.divide.DivideIntoGivingStatement;
import io.proleap.cobol.asg.metamodel.procedure.divide.DivideIntoStatement;
import io.proleap.cobol.asg.metamodel.procedure.divide.DivideStatement;
import io.proleap.cobol.asg.metamodel.procedure.evaluate.AlsoCondition;
import io.proleap.cobol.asg.metamodel.procedure.evaluate.AlsoSelect;
import io.proleap.cobol.asg.metamodel.procedure.evaluate.Condition;
import io.proleap.cobol.asg.metamodel.procedure.evaluate.EvaluateStatement;
import io.proleap.cobol.asg.metamodel.procedure.evaluate.When;
import io.proleap.cobol.asg.metamodel.procedure.evaluate.WhenPhrase;
import io.proleap.cobol.asg.metamodel.procedure.execcics.ExecCicsStatement;
import io.proleap.cobol.asg.metamodel.procedure.execsql.ExecSqlStatement;
import io.proleap.cobol.asg.metamodel.procedure.execsqlims.ExecSqlImsStatement;
import io.proleap.cobol.asg.metamodel.procedure.exit.ExitStatement;
import io.proleap.cobol.asg.metamodel.procedure.goback.GobackStatement;
import io.proleap.cobol.asg.metamodel.procedure.gotostmt.GoToStatement;
import io.proleap.cobol.asg.metamodel.procedure.ifstmt.IfStatement;
import io.proleap.cobol.asg.metamodel.procedure.initialize.InitializeStatement;
import io.proleap.cobol.asg.metamodel.procedure.inspect.AllLeading;
import io.proleap.cobol.asg.metamodel.procedure.inspect.BeforeAfterPhrase;
import io.proleap.cobol.asg.metamodel.procedure.inspect.InspectStatement;
import io.proleap.cobol.asg.metamodel.procedure.inspect.ReplacingAllLeading;
import io.proleap.cobol.asg.metamodel.procedure.inspect.ReplacingAllLeadings;
import io.proleap.cobol.asg.metamodel.procedure.inspect.ReplacingCharacters;
import io.proleap.cobol.asg.metamodel.procedure.move.MoveCorrespondingToStatetement;
import io.proleap.cobol.asg.metamodel.procedure.move.MoveStatement;
import io.proleap.cobol.asg.metamodel.procedure.multiply.ByOperand;
import io.proleap.cobol.asg.metamodel.procedure.multiply.GivingResult;
import io.proleap.cobol.asg.metamodel.procedure.multiply.MultiplyStatement;
import io.proleap.cobol.asg.metamodel.procedure.open.OpenStatement;
import io.proleap.cobol.asg.metamodel.procedure.perform.PerformInlineStatement;
import io.proleap.cobol.asg.metamodel.procedure.perform.PerformProcedureStatement;
import io.proleap.cobol.asg.metamodel.procedure.perform.PerformStatement;
import io.proleap.cobol.asg.metamodel.procedure.perform.PerformType;
import io.proleap.cobol.asg.metamodel.procedure.read.ReadStatement;
import io.proleap.cobol.asg.metamodel.procedure.rewrite.RewriteStatement;
import io.proleap.cobol.asg.metamodel.procedure.search.SearchStatement;
import io.proleap.cobol.asg.metamodel.procedure.set.SetStatement;
import io.proleap.cobol.asg.metamodel.procedure.set.SetTo;
import io.proleap.cobol.asg.metamodel.procedure.start.StartStatement;
import io.proleap.cobol.asg.metamodel.procedure.stop.StopStatement;
import io.proleap.cobol.asg.metamodel.procedure.string.Sendings;
import io.proleap.cobol.asg.metamodel.procedure.string.StringStatement;
import io.proleap.cobol.asg.metamodel.procedure.subtract.Minuend;
import io.proleap.cobol.asg.metamodel.procedure.subtract.SubtractCorrespondingStatement;
import io.proleap.cobol.asg.metamodel.procedure.subtract.SubtractFromGivingStatement;
import io.proleap.cobol.asg.metamodel.procedure.subtract.SubtractFromStatement;
import io.proleap.cobol.asg.metamodel.procedure.subtract.SubtractStatement;
import io.proleap.cobol.asg.metamodel.procedure.subtract.Subtrahend;
import io.proleap.cobol.asg.metamodel.procedure.unstring.Into;
import io.proleap.cobol.asg.metamodel.procedure.unstring.UnstringStatement;
import io.proleap.cobol.asg.metamodel.procedure.write.WriteStatement;
import io.proleap.cobol.asg.metamodel.valuestmt.ArithmeticValueStmt;
import io.proleap.cobol.asg.metamodel.valuestmt.CallValueStmt;
import io.proleap.cobol.asg.metamodel.valuestmt.ConditionValueStmt;
import io.proleap.cobol.asg.metamodel.valuestmt.LiteralValueStmt;
import io.proleap.cobol.asg.metamodel.valuestmt.RelationConditionValueStmt;
import io.proleap.cobol.asg.metamodel.valuestmt.Subscript;
import io.proleap.cobol.asg.metamodel.valuestmt.ValueStmt;
import io.proleap.cobol.asg.metamodel.valuestmt.arithmetic.Basis;
import io.proleap.cobol.asg.metamodel.valuestmt.arithmetic.MultDiv;
import io.proleap.cobol.asg.metamodel.valuestmt.arithmetic.MultDivs;
import io.proleap.cobol.asg.metamodel.valuestmt.arithmetic.PlusMinus;
import io.proleap.cobol.asg.metamodel.valuestmt.arithmetic.Power;
import io.proleap.cobol.asg.metamodel.valuestmt.arithmetic.Powers;
import io.proleap.cobol.asg.metamodel.valuestmt.condition.AndOrCondition;
import io.proleap.cobol.asg.metamodel.valuestmt.condition.ClassCondition;
import io.proleap.cobol.asg.metamodel.valuestmt.condition.CombinableCondition;
import io.proleap.cobol.asg.metamodel.valuestmt.condition.ConditionNameReference;
import io.proleap.cobol.asg.metamodel.valuestmt.condition.SimpleCondition;
import io.proleap.cobol.asg.metamodel.valuestmt.relation.ArithmeticComparison;
import io.proleap.cobol.asg.metamodel.valuestmt.relation.CombinedComparison;
import io.proleap.cobol.asg.metamodel.valuestmt.relation.CombinedCondition;
import io.proleap.cobol.asg.metamodel.valuestmt.relation.SignCondition;

import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Maps ProLeap ASG Statements into Canonical IR StatementDto representations,
 * resolving source and target field IDs via typed ASG nodes, qualified paths,
 * Condition-88 bindings, reference modifications, and FD record mappings.
 */
public class StatementMapper {

    private static final Pattern QUALIFIED_CHAIN_PATTERN = Pattern.compile(
            "(?i)\\b([A-Z0-9][A-Z0-9_-]*(?:\\s+(?:OF|IN)\\s+[A-Z0-9][A-Z0-9_-]*)+)\\b"
    );
    private static final Pattern REF_MOD_PATTERN = Pattern.compile(
            "^([A-Z0-9][A-Z0-9_-]*)(?:\\s+(?:OF|IN)\\s+[A-Z0-9][A-Z0-9_-]*)*(?:\\s*\\([^:()]+\\))*\\s*\\(\\s*([^():]+?)\\s*:\\s*([^()]*?)\\s*\\)\\s*$",
            Pattern.CASE_INSENSITIVE
    );
    private static final Pattern QUOTED_LITERAL_PATTERN = Pattern.compile("'([^']*(?:''[^']*)*)'|\"([^\"]*(?:\"\"[^\"]*)*)\"");
    private static final Set<String> FIGURATIVE_LITERALS = new HashSet<>(Arrays.asList(
            "SPACE", "SPACES", "ZERO", "ZEROS", "ZEROES", "HIGH-VALUE", "HIGH-VALUES",
            "LOW-VALUE", "LOW-VALUES", "QUOTE", "QUOTES", "NULL", "NULLS", "TRUE", "FALSE"
    ));

    private static class SymbolContext {
        final Map<DataDescriptionEntry, IrModel.Condition88Dto> conditionByEntry = new IdentityHashMap<>();
        final Map<String, IrModel.Condition88Dto> conditionByName = new HashMap<>();
        final Map<String, List<String>> fileToRecordIds = new HashMap<>();
    }

    private static final ThreadLocal<SymbolContext> ACTIVE_CONTEXT = new ThreadLocal<>();

    public static void setSymbolContext(
            IrModel.DataDictionaryDto dict,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        SymbolContext ctx = new SymbolContext();
        if (dict != null) {
            indexFieldConditions(dict.workingStorageSection, ctx);
            indexFieldConditions(dict.linkageSection, ctx);
            indexFieldConditions(dict.localStorageSection, ctx);
            for (IrModel.FileDescriptionDto fd : dict.fileSection) {
                indexFieldConditions(fd.records, ctx);
                List<String> recIds = new ArrayList<>();
                for (IrModel.DataFieldDto rec : fd.records) {
                    if (rec.id != null) {
                        recIds.add(rec.id);
                    }
                }
                if (!recIds.isEmpty()) {
                    if (fd.name != null && !fd.name.trim().isEmpty()) {
                        ctx.fileToRecordIds.put(fd.name.trim().toUpperCase(), recIds);
                    }
                    if (fd.selectName != null && !fd.selectName.trim().isEmpty()) {
                        ctx.fileToRecordIds.put(fd.selectName.trim().toUpperCase(), recIds);
                    }
                }
            }
        }
        ACTIVE_CONTEXT.set(ctx);
    }

    public static void clearSymbolContext() {
        ACTIVE_CONTEXT.remove();
    }

    private static void indexFieldConditions(List<IrModel.DataFieldDto> fields, SymbolContext ctx) {
        if (fields == null) return;
        for (IrModel.DataFieldDto f : fields) {
            if (f.conditions88 != null) {
                for (IrModel.Condition88Dto c88 : f.conditions88) {
                    if (c88.asgEntry != null) {
                        ctx.conditionByEntry.put(c88.asgEntry, c88);
                    }
                    if (c88.name != null && !c88.name.trim().isEmpty()) {
                        ctx.conditionByName.putIfAbsent(c88.name.trim().toUpperCase(), c88);
                    }
                    if (f.qualifiedName != null && c88.name != null) {
                        ctx.conditionByName.put((f.qualifiedName + "." + c88.name).toUpperCase(), c88);
                    }
                }
            }
            indexFieldConditions(f.children, ctx);
        }
    }

    public static IrModel.StatementDto mapStatement(
            Statement stmt,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {

        if (stmt == null) return null;

        IrModel.StatementDto dto = new IrModel.StatementDto();
        dto.location = new IrModel.SourceLocationDto(stmt.getCtx());
        dto.type = stmt.getStatementType() != null ? stmt.getStatementType().toString() : "UNKNOWN";
        if (stmt.getCtx() != null) {
            dto.rawText = CobolTextCleaner.cleanContextText(stmt.getCtx());
        }

        // 1. MOVE Statement
        if (stmt instanceof MoveStatement) {
            mapMoveStatement((MoveStatement) stmt, dto, entryToIdMap, nameToIdMap);
        }
        // 2. PERFORM Statement
        else if (stmt instanceof PerformStatement) {
            mapPerformStatement((PerformStatement) stmt, dto, entryToIdMap, nameToIdMap);
        }
        // 3. IF Statement
        else if (stmt instanceof IfStatement) {
            mapIfStatement((IfStatement) stmt, dto, entryToIdMap, nameToIdMap);
        }
        // 4. EVALUATE Statement
        else if (stmt instanceof EvaluateStatement) {
            mapEvaluateStatement((EvaluateStatement) stmt, dto, entryToIdMap, nameToIdMap);
        }
        // 5. CALL Statement
        else if (stmt instanceof CallStatement) {
            mapCallStatement((CallStatement) stmt, dto, entryToIdMap, nameToIdMap);
        }
        // 6. COMPUTE & Arithmetic Statements
        else if (stmt instanceof ComputeStatement) {
            mapComputeStatement((ComputeStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof AddStatement) {
            mapAddStatement((AddStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof SubtractStatement) {
            mapSubtractStatement((SubtractStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof MultiplyStatement) {
            mapMultiplyStatement((MultiplyStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof DivideStatement) {
            mapDivideStatement((DivideStatement) stmt, dto, entryToIdMap, nameToIdMap);
        }
        // 7. I/O Statements
        else if (stmt instanceof ReadStatement) {
            mapReadStatement((ReadStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof WriteStatement) {
            mapWriteStatement((WriteStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof RewriteStatement) {
            mapRewriteStatement((RewriteStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof DeleteStatement) {
            DeleteStatement del = (DeleteStatement) stmt;
            dto.type = "DELETE";
            dto.operation = "DELETE";
            dto.expression = CobolTextCleaner.cleanContextText(stmt.getCtx());
            if (del.getFileCall() != null && del.getFileCall().getName() != null) {
                dto.file = del.getFileCall().getName();
            }
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
            if (del.getInvalidKeyPhrase() != null && del.getInvalidKeyPhrase().getStatements() != null) {
                dto.invalidKeyStatements = mapStatements(del.getInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
            }
            if (del.getNotInvalidKeyPhrase() != null && del.getNotInvalidKeyPhrase().getStatements() != null) {
                dto.notInvalidKeyStatements = mapStatements(del.getNotInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
            }
        } else if (stmt instanceof OpenStatement) {
            dto.type = "OPEN";
            dto.operation = "OPEN";
            dto.expression = CobolTextCleaner.cleanContextText(stmt.getCtx());
        } else if (stmt instanceof CloseStatement) {
            dto.type = "CLOSE";
            dto.operation = "CLOSE";
            dto.expression = CobolTextCleaner.cleanContextText(stmt.getCtx());
        } else if (stmt instanceof StartStatement) {
            StartStatement start = (StartStatement) stmt;
            dto.type = "START";
            dto.operation = "START";
            dto.expression = CobolTextCleaner.cleanContextText(stmt.getCtx());
            if (start.getFileCall() != null && start.getFileCall().getName() != null) {
                dto.file = start.getFileCall().getName();
            }
            if (start.getKey() != null && start.getKey().getComparisonCall() != null) {
                resolveCallInto(start.getKey().getComparisonCall(), dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            }
            if (start.getInvalidKeyPhrase() != null && start.getInvalidKeyPhrase().getStatements() != null) {
                dto.invalidKeyStatements = mapStatements(start.getInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
            }
            if (start.getNotInvalidKeyPhrase() != null && start.getNotInvalidKeyPhrase().getStatements() != null) {
                dto.notInvalidKeyStatements = mapStatements(start.getNotInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
            }
        }
        // 8. GO TO Statement
        else if (stmt instanceof GoToStatement) {
            GoToStatement gotoStmt = (GoToStatement) stmt;
            dto.type = "GO_TO";
            dto.operation = "GO_TO";
            if (gotoStmt.getSimple() != null && gotoStmt.getSimple().getProcedureCall() != null) {
                dto.target = gotoStmt.getSimple().getProcedureCall().getName();
            } else if (gotoStmt.getDependingOnPhrase() != null && gotoStmt.getDependingOnPhrase().getCtx() != null) {
                dto.dependingOn = CobolTextCleaner.cleanContextText(gotoStmt.getDependingOnPhrase().getCtx());
                addResolvedFieldIds(dto.dependingOn, nameToIdMap, dto.sourceFieldIds);
            }
        }
        // 9. DISPLAY / ACCEPT / INITIALIZE / SET
        else if (stmt instanceof DisplayStatement) {
            DisplayStatement disp = (DisplayStatement) stmt;
            dto.type = "DISPLAY";
            List<String> ops = new ArrayList<>();
            if (disp.getOperands() != null) {
                for (var op : disp.getOperands()) {
                    if (op.getCtx() != null) {
                        ops.add(CobolTextCleaner.cleanContextText(op.getCtx()));
                    }
                    if (op.getOperandValueStmt() != null) {
                        resolveValueStmt(op.getOperandValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                    } else if (op.getCtx() != null) {
                        String opText = CobolTextCleaner.cleanContextText(op.getCtx());
                        addResolvedFieldIds(opText, nameToIdMap, dto.sourceFieldIds);
                        extractLiteralsFromText(opText, dto.literalValues);
                    }
                }
            }
            dto.operands = ops;
        } else if (stmt instanceof AcceptStatement) {
            AcceptStatement acc = (AcceptStatement) stmt;
            dto.type = "ACCEPT";
            dto.operation = "ACCEPT";
            dto.expression = CobolTextCleaner.cleanContextText(stmt.getCtx());
            if (acc.getAcceptCall() != null) {
                resolveCallInto(acc.getAcceptCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
            } else {
                addResolvedFieldIds(dto.expression, nameToIdMap, dto.targetFieldIds);
            }
        } else if (stmt instanceof InitializeStatement) {
            InitializeStatement init = (InitializeStatement) stmt;
            dto.type = "INITIALIZE";
            List<String> targets = new ArrayList<>();
            if (init.getDataItemCalls() != null) {
                for (Call c : init.getDataItemCalls()) {
                    targets.add(c.getName() != null ? c.getName() : CobolTextCleaner.cleanContextText(c.getCtx()));
                    resolveCallInto(c, dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
            dto.targets = targets;
        } else if (stmt instanceof SetStatement) {
            mapSetStatement((SetStatement) stmt, dto, entryToIdMap, nameToIdMap);
        }
        // 10. STRING / UNSTRING / INSPECT / SEARCH
        else if (stmt instanceof StringStatement) {
            mapStringStatement((StringStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof UnstringStatement) {
            mapUnstringStatement((UnstringStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof InspectStatement) {
            mapInspectStatement((InspectStatement) stmt, dto, entryToIdMap, nameToIdMap);
        } else if (stmt instanceof SearchStatement) {
            mapSearchStatement((SearchStatement) stmt, dto, entryToIdMap, nameToIdMap);
        }
        // 11. Flow Termination Statements
        else if (stmt instanceof GobackStatement) {
            dto.type = "GOBACK";
            dto.operation = "GOBACK";
        } else if (stmt instanceof StopStatement) {
            dto.type = "STOP";
            dto.operation = "STOP";
            dto.expression = CobolTextCleaner.cleanContextText(stmt.getCtx());
        } else if (stmt instanceof ExitStatement) {
            dto.type = "EXIT";
            dto.operation = "EXIT";
        }
        // 12. Embedded Subsystems (EXEC SQL / EXEC CICS / EXEC SQLIMS)
        else if (stmt instanceof ExecSqlStatement) {
            ExecSqlStatement sql = (ExecSqlStatement) stmt;
            dto.type = "EXEC_SQL";
            dto.subsystem = "SQL";
            dto.rawPayload = sql.getExecSqlText() != null ? sql.getExecSqlText() : CobolTextCleaner.cleanContextText(sql.getCtx());
        } else if (stmt instanceof ExecCicsStatement) {
            ExecCicsStatement cics = (ExecCicsStatement) stmt;
            dto.type = "EXEC_CICS";
            dto.subsystem = "CICS";
            dto.rawPayload = cics.getExecCicsText() != null ? cics.getExecCicsText() : CobolTextCleaner.cleanContextText(cics.getCtx());
        } else if (stmt instanceof ExecSqlImsStatement) {
            dto.type = "EXEC_SQLIMS";
            dto.subsystem = "SQLIMS";
            dto.rawPayload = CobolTextCleaner.cleanContextText(stmt.getCtx());
        }

        return dto;
    }

    private static void mapMoveStatement(
            MoveStatement move,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "MOVE";
        if (move.getMoveToStatement() != null) {
            var moveTo = move.getMoveToStatement();
            if (moveTo.getSendingArea() != null) {
                if (moveTo.getSendingArea().getCtx() != null) {
                    dto.fromExpr = CobolTextCleaner.cleanContextText(moveTo.getSendingArea().getCtx());
                }
                if (moveTo.getSendingArea().getSendingAreaValueStmt() != null) {
                    resolveValueStmt(moveTo.getSendingArea().getSendingAreaValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                } else if (dto.fromExpr != null) {
                    addResolvedFieldIds(dto.fromExpr, nameToIdMap, dto.sourceFieldIds);
                    extractLiteralsFromText(dto.fromExpr, dto.literalValues);
                }
            }
            List<String> targets = new ArrayList<>();
            if (moveTo.getReceivingAreaCalls() != null) {
                for (Call call : moveTo.getReceivingAreaCalls()) {
                    targets.add(callLabel(call));
                    resolveCallInto(call, dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
            dto.toTargets = targets;
        } else if (move.getMoveCorrespondingToStatement() != null) {
            MoveCorrespondingToStatetement corr = move.getMoveCorrespondingToStatement();
            dto.isCorresponding = true;
            if (corr.getCtx() != null) {
                dto.correspondingText = CobolTextCleaner.cleanContextText(corr.getCtx());
            }
            if (corr.getMoveToCorrespondingSendingArea() != null && corr.getMoveToCorrespondingSendingArea().getSendingAreaCall() != null) {
                Call sendCall = corr.getMoveToCorrespondingSendingArea().getSendingAreaCall();
                dto.fromExpr = callLabel(sendCall);
                resolveCallInto(sendCall, dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            } else if (dto.correspondingText != null) {
                addResolvedFieldIds(dto.correspondingText, nameToIdMap, dto.sourceFieldIds);
            }
            List<String> targets = new ArrayList<>();
            if (corr.getReceivingAreaCalls() != null) {
                for (Call call : corr.getReceivingAreaCalls()) {
                    targets.add(callLabel(call));
                    resolveCallInto(call, dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
            dto.toTargets = targets;
        }
    }

    private static void mapPerformStatement(
            PerformStatement perf,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "PERFORM";
        if (perf.getPerformProcedureStatement() != null) {
            PerformProcedureStatement proc = perf.getPerformProcedureStatement();
            List<String> targets = new ArrayList<>();
            if (proc.getCalls() != null) {
                for (Call c : proc.getCalls()) {
                    targets.add(callLabel(c));
                }
            }
            if (!targets.isEmpty()) {
                dto.target = targets.get(0);
                if (targets.size() > 1) {
                    dto.thru = targets.get(targets.size() - 1);
                }
            }
            if (proc.getPerformType() != null) {
                mapPerformType(proc.getPerformType(), dto, nameToIdMap);
            }
        } else if (perf.getPerformInlineStatement() != null) {
            PerformInlineStatement inline = perf.getPerformInlineStatement();
            dto.isInline = true;
            if (inline.getPerformType() != null) {
                mapPerformType(inline.getPerformType(), dto, nameToIdMap);
            }
            if (inline.getStatements() != null && !inline.getStatements().isEmpty()) {
                dto.nestedStatements = new ArrayList<>();
                for (Statement nested : inline.getStatements()) {
                    IrModel.StatementDto nestedDto = mapStatement(nested, entryToIdMap, nameToIdMap);
                    if (nestedDto != null) dto.nestedStatements.add(nestedDto);
                }
            }
        }
    }

    private static void mapIfStatement(
            IfStatement ifStmt,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "IF";
        if (ifStmt.getCondition() != null) {
            if (ifStmt.getCondition().getCtx() != null) {
                dto.condition = CobolTextCleaner.cleanContextText(ifStmt.getCondition().getCtx());
            }
            resolveValueStmt(ifStmt.getCondition(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            if (dto.condition != null) {
                addResolvedFieldIds(dto.condition, nameToIdMap, dto.sourceFieldIds);
                extractLiteralsFromText(dto.condition, dto.literalValues);
            }
        }
        if (ifStmt.getThen() != null && ifStmt.getThen().getStatements() != null) {
            dto.thenStatements = new ArrayList<>();
            for (Statement thenStmt : ifStmt.getThen().getStatements()) {
                IrModel.StatementDto s = mapStatement(thenStmt, entryToIdMap, nameToIdMap);
                if (s != null) dto.thenStatements.add(s);
            }
        }
        if (ifStmt.getElse() != null && ifStmt.getElse().getStatements() != null) {
            dto.elseStatements = new ArrayList<>();
            for (Statement elseStmt : ifStmt.getElse().getStatements()) {
                IrModel.StatementDto s = mapStatement(elseStmt, entryToIdMap, nameToIdMap);
                if (s != null) dto.elseStatements.add(s);
            }
        }
    }

    private static void mapEvaluateStatement(
            EvaluateStatement eval,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "EVALUATE";
        List<String> subjects = new ArrayList<>();
        if (eval.getSelect() != null) {
            if (eval.getSelect().getCtx() != null) {
                subjects.add(CobolTextCleaner.cleanContextText(eval.getSelect().getCtx()));
            }
            if (eval.getSelect().getSelectValueStmt() != null) {
                resolveValueStmt(eval.getSelect().getSelectValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            }
        }
        if (eval.getAlsoSelects() != null) {
            for (AlsoSelect also : eval.getAlsoSelects()) {
                if (also.getCtx() != null) {
                    subjects.add(CobolTextCleaner.cleanContextText(also.getCtx()));
                }
                if (also.getSelect() != null && also.getSelect().getSelectValueStmt() != null) {
                    resolveValueStmt(also.getSelect().getSelectValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
        }
        dto.subjects = subjects;

        if (eval.getWhenPhrases() != null) {
            dto.whenBranches = new ArrayList<>();
            for (WhenPhrase wp : eval.getWhenPhrases()) {
                IrModel.EvaluateWhenBranchDto branch = new IrModel.EvaluateWhenBranchDto();
                if (wp.getWhens() != null) {
                    for (When w : wp.getWhens()) {
                        if (w.getCtx() != null) {
                            String wText = CobolTextCleaner.cleanContextText(w.getCtx());
                            branch.conditions.add(wText);
                            addResolvedFieldIds(wText, nameToIdMap, dto.sourceFieldIds);
                            extractLiteralsFromText(wText, dto.literalValues);
                        }
                        resolveEvaluateCondition(w.getCondition(), dto, entryToIdMap, nameToIdMap);
                        if (w.getAlsoConditions() != null) {
                            for (AlsoCondition ac : w.getAlsoConditions()) {
                                resolveEvaluateCondition(ac.getCondition(), dto, entryToIdMap, nameToIdMap);
                            }
                        }
                    }
                }
                if (wp.getStatements() != null) {
                    for (Statement s : wp.getStatements()) {
                        IrModel.StatementDto mapped = mapStatement(s, entryToIdMap, nameToIdMap);
                        if (mapped != null) branch.statements.add(mapped);
                    }
                }
                dto.whenBranches.add(branch);
            }
        }

        if (eval.getWhenOther() != null && eval.getWhenOther().getStatements() != null) {
            dto.whenOtherStatements = new ArrayList<>();
            for (Statement s : eval.getWhenOther().getStatements()) {
                IrModel.StatementDto mapped = mapStatement(s, entryToIdMap, nameToIdMap);
                if (mapped != null) dto.whenOtherStatements.add(mapped);
            }
        }
    }

    private static void resolveEvaluateCondition(
            Condition cond,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        if (cond == null) return;
        if (cond.getConditionValueStmt() != null) {
            resolveValueStmt(cond.getConditionValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
        }
        if (cond.getValue() != null && cond.getValue().getValueStmt() != null) {
            resolveValueStmt(cond.getValue().getValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
        }
        if (cond.getThrough() != null && cond.getThrough().getValue() != null && cond.getThrough().getValue().getValueStmt() != null) {
            resolveValueStmt(cond.getThrough().getValue().getValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
        }
    }

    private static void mapCallStatement(
            CallStatement call,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "CALL";
        if (call.getProgramValueStmt() != null) {
            if (call.getProgramValueStmt().getCtx() != null) {
                dto.program = CobolTextCleaner.cleanContextText(call.getProgramValueStmt().getCtx());
            }
            if (call.getProgramValueStmt() instanceof CallValueStmt) {
                resolveCallInto(((CallValueStmt) call.getProgramValueStmt()).getCall(), dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            }
        }
        if (call.getUsingPhrase() != null && call.getUsingPhrase().getUsingParameters() != null) {
            dto.usingParameters = new ArrayList<>();
            int ordinal = 0;
            for (var p : call.getUsingPhrase().getUsingParameters()) {
                if (p.getCtx() != null) {
                    dto.usingParameters.add(CobolTextCleaner.cleanContextText(p.getCtx()));
                }
                if (p.getByReferencePhrase() != null && p.getByReferencePhrase().getByReferences() != null) {
                    for (var br : p.getByReferencePhrase().getByReferences()) {
                        ordinal = recordCallArgument(ordinal, "BY_REFERENCE", br.getValueStmt(), br.getCtx(), dto, entryToIdMap, nameToIdMap);
                    }
                } else if (p.getByContentPhrase() != null && p.getByContentPhrase().getByContents() != null) {
                    for (var bc : p.getByContentPhrase().getByContents()) {
                        ordinal = recordCallArgument(ordinal, "BY_CONTENT", bc.getValueStmt(), bc.getCtx(), dto, entryToIdMap, nameToIdMap);
                    }
                } else if (p.getByValuePhrase() != null && p.getByValuePhrase().getByValues() != null) {
                    for (var bv : p.getByValuePhrase().getByValues()) {
                        ordinal = recordCallArgument(ordinal, "BY_VALUE", bv.getValueStmt(), bv.getCtx(), dto, entryToIdMap, nameToIdMap);
                    }
                } else if (p.getCtx() != null) {
                    String pText = CobolTextCleaner.cleanContextText(p.getCtx());
                    addResolvedFieldIds(pText, nameToIdMap, dto.sourceFieldIds);
                    String fid = resolveQualifiedOrSimpleId(pText, nameToIdMap);
                    dto.callArguments.add(new IrModel.UsingParameterDto(ordinal++, pText, fid, "BY_REFERENCE"));
                }
            }
        }
        if (call.getGivingPhrase() != null) {
            if (call.getGivingPhrase().getGivingCall() != null) {
                Call gc = call.getGivingPhrase().getGivingCall();
                dto.giving = callLabel(gc);
                resolveCallInto(gc, dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
            } else if (call.getGivingPhrase().getCtx() != null) {
                dto.giving = CobolTextCleaner.cleanContextText(call.getGivingPhrase().getCtx());
                addResolvedFieldIds(dto.giving, nameToIdMap, dto.targetFieldIds);
            }
        }
        if (call.getOnExceptionClause() != null && call.getOnExceptionClause().getStatements() != null) {
            dto.onExceptionStatements = mapStatements(call.getOnExceptionClause().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (call.getNotOnExceptionClause() != null && call.getNotOnExceptionClause().getStatements() != null) {
            dto.notOnExceptionStatements = mapStatements(call.getNotOnExceptionClause().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static int recordCallArgument(
            int ordinal,
            String mode,
            ValueStmt vs,
            org.antlr.v4.runtime.ParserRuleContext fallbackCtx,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        String argName = vs != null && vs.getCtx() != null
                ? CobolTextCleaner.cleanContextText(vs.getCtx())
                : (fallbackCtx != null ? CobolTextCleaner.cleanContextText(fallbackCtx) : "");
        List<String> argIds = new ArrayList<>();
        if (vs != null) {
            resolveValueStmt(vs, dto, argIds, true, entryToIdMap, nameToIdMap);
        } else if (!argName.isEmpty()) {
            addResolvedFieldIds(argName, nameToIdMap, argIds);
        }
        for (String id : argIds) {
            addUnique(dto.sourceFieldIds, id);
            if ("BY_REFERENCE".equals(mode)) {
                addUnique(dto.targetFieldIds, id);
            }
        }
        String primaryFid = argIds.isEmpty() ? null : argIds.get(0);
        dto.callArguments.add(new IrModel.UsingParameterDto(ordinal, argName, primaryFid, mode));
        return ordinal + 1;
    }

    private static void mapComputeStatement(
            ComputeStatement comp,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "COMPUTE";
        if (comp.getArithmeticExpression() != null) {
            if (comp.getArithmeticExpression().getCtx() != null) {
                dto.expression = CobolTextCleaner.cleanContextText(comp.getArithmeticExpression().getCtx());
            }
            resolveValueStmt(comp.getArithmeticExpression(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
        }
        List<String> targets = new ArrayList<>();
        if (comp.getStores() != null) {
            for (var store : comp.getStores()) {
                if (store.getCtx() != null) targets.add(CobolTextCleaner.cleanContextText(store.getCtx()));
                resolveCallInto(store.getStoreCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
            }
        }
        dto.targets = targets;
        if (comp.getOnSizeErrorPhrase() != null && comp.getOnSizeErrorPhrase().getStatements() != null) {
            dto.onSizeErrorStatements = mapStatements(comp.getOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (comp.getNotOnSizeErrorPhrase() != null && comp.getNotOnSizeErrorPhrase().getStatements() != null) {
            dto.notOnSizeErrorStatements = mapStatements(comp.getNotOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapAddStatement(
            AddStatement add,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "ADD";
        dto.operation = "ADD";
        dto.expression = CobolTextCleaner.cleanContextText(add.getCtx());
        List<String> targets = new ArrayList<>();

        if (add.getAddToStatement() != null) {
            AddToStatement sub = add.getAddToStatement();
            if (sub.getFroms() != null) {
                for (From f : sub.getFroms()) {
                    resolveValueStmt(f.getFromValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
            if (sub.getTos() != null) {
                for (To t : sub.getTos()) {
                    targets.add(callLabel(t.getToCall()));
                    resolveCallInto(t.getToCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
        } else if (add.getAddToGivingStatement() != null) {
            AddToGivingStatement sub = add.getAddToGivingStatement();
            if (sub.getFroms() != null) {
                for (From f : sub.getFroms()) {
                    resolveValueStmt(f.getFromValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
            if (sub.getTos() != null) {
                for (ToGiving tg : sub.getTos()) {
                    resolveValueStmt(tg.getToValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
            if (sub.getGivings() != null) {
                for (var g : sub.getGivings()) {
                    targets.add(callLabel(g.getGivingCall()));
                    resolveCallInto(g.getGivingCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
        } else if (add.getAddCorrespondingStatement() != null) {
            AddCorrespondingStatement sub = add.getAddCorrespondingStatement();
            dto.isCorresponding = true;
            if (sub.getFromCall() != null) {
                resolveCallInto(sub.getFromCall(), dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            }
            if (sub.getTo() != null && sub.getTo().getToCall() != null) {
                targets.add(callLabel(sub.getTo().getToCall()));
                resolveCallInto(sub.getTo().getToCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
            }
        } else {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
        }

        if (!targets.isEmpty()) dto.targets = targets;
        if (add.getOnSizeErrorPhrase() != null && add.getOnSizeErrorPhrase().getStatements() != null) {
            dto.onSizeErrorStatements = mapStatements(add.getOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (add.getNotOnSizeErrorPhrase() != null && add.getNotOnSizeErrorPhrase().getStatements() != null) {
            dto.notOnSizeErrorStatements = mapStatements(add.getNotOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapSubtractStatement(
            SubtractStatement sub,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "SUBTRACT";
        dto.operation = "SUBTRACT";
        dto.expression = CobolTextCleaner.cleanContextText(sub.getCtx());
        List<String> targets = new ArrayList<>();

        if (sub.getSubtractFromStatement() != null) {
            SubtractFromStatement sf = sub.getSubtractFromStatement();
            if (sf.getSubtrahends() != null) {
                for (Subtrahend s : sf.getSubtrahends()) {
                    resolveValueStmt(s.getSubtrahendValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
            if (sf.getMinuends() != null) {
                for (Minuend m : sf.getMinuends()) {
                    targets.add(callLabel(m.getMinuendCall()));
                    resolveCallInto(m.getMinuendCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
        } else if (sub.getSubtractFromGivingStatement() != null) {
            SubtractFromGivingStatement sfg = sub.getSubtractFromGivingStatement();
            if (sfg.getSubtrahends() != null) {
                for (Subtrahend s : sfg.getSubtrahends()) {
                    resolveValueStmt(s.getSubtrahendValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
            if (sfg.getMinuend() != null) {
                resolveValueStmt(sfg.getMinuend().getMinuendValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            }
            if (sfg.getGivings() != null) {
                for (var g : sfg.getGivings()) {
                    targets.add(callLabel(g.getGivingCall()));
                    resolveCallInto(g.getGivingCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
        } else if (sub.getSubtractCorrespondingStatement() != null) {
            SubtractCorrespondingStatement sc = sub.getSubtractCorrespondingStatement();
            dto.isCorresponding = true;
            if (sc.getSubtrahendCall() != null) {
                resolveCallInto(sc.getSubtrahendCall(), dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            }
            if (sc.getMinuend() != null && sc.getMinuend().getMinuendCall() != null) {
                targets.add(callLabel(sc.getMinuend().getMinuendCall()));
                resolveCallInto(sc.getMinuend().getMinuendCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
            }
        } else {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
        }

        if (!targets.isEmpty()) dto.targets = targets;
        if (sub.getOnSizeErrorPhrase() != null && sub.getOnSizeErrorPhrase().getStatements() != null) {
            dto.onSizeErrorStatements = mapStatements(sub.getOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (sub.getNotOnSizeErrorPhrase() != null && sub.getNotOnSizeErrorPhrase().getStatements() != null) {
            dto.notOnSizeErrorStatements = mapStatements(sub.getNotOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapMultiplyStatement(
            MultiplyStatement mul,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "MULTIPLY";
        dto.operation = "MULTIPLY";
        dto.expression = CobolTextCleaner.cleanContextText(mul.getCtx());
        List<String> targets = new ArrayList<>();

        if (mul.getOperandValueStmt() != null) {
            resolveValueStmt(mul.getOperandValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
        }
        if (mul.getGivingPhrase() != null) {
            if (mul.getGivingPhrase().getGivingOperand() != null) {
                resolveValueStmt(mul.getGivingPhrase().getGivingOperand().getOperandValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            }
            if (mul.getGivingPhrase().getGivingResults() != null) {
                for (GivingResult res : mul.getGivingPhrase().getGivingResults()) {
                    targets.add(callLabel(res.getResultCall()));
                    resolveCallInto(res.getResultCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
        } else if (mul.getByPhrase() != null && mul.getByPhrase().getByOperands() != null) {
            for (ByOperand op : mul.getByPhrase().getByOperands()) {
                targets.add(callLabel(op.getOperandCall()));
                resolveCallInto(op.getOperandCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
            }
        } else if (dto.sourceFieldIds.isEmpty()) {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
        }

        if (!targets.isEmpty()) dto.targets = targets;
        if (mul.getOnSizeErrorPhrase() != null && mul.getOnSizeErrorPhrase().getStatements() != null) {
            dto.onSizeErrorStatements = mapStatements(mul.getOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (mul.getNotOnSizeErrorPhrase() != null && mul.getNotOnSizeErrorPhrase().getStatements() != null) {
            dto.notOnSizeErrorStatements = mapStatements(mul.getNotOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapDivideStatement(
            DivideStatement div,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "DIVIDE";
        dto.operation = "DIVIDE";
        dto.expression = CobolTextCleaner.cleanContextText(div.getCtx());
        List<String> targets = new ArrayList<>();

        if (div.getOperandValueStmt() != null) {
            resolveValueStmt(div.getOperandValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
        }
        if (div.getDivideIntoGivingStatement() != null) {
            DivideIntoGivingStatement sub = div.getDivideIntoGivingStatement();
            resolveValueStmt(sub.getIntoValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            if (sub.getGivingPhrase() != null && sub.getGivingPhrase().getGivings() != null) {
                for (var g : sub.getGivingPhrase().getGivings()) {
                    targets.add(callLabel(g.getGivingCall()));
                    resolveCallInto(g.getGivingCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
        } else if (div.getDivideByGivingStatement() != null) {
            DivideByGivingStatement sub = div.getDivideByGivingStatement();
            resolveValueStmt(sub.getByValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            if (sub.getGivingPhrase() != null && sub.getGivingPhrase().getGivings() != null) {
                for (var g : sub.getGivingPhrase().getGivings()) {
                    targets.add(callLabel(g.getGivingCall()));
                    resolveCallInto(g.getGivingCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
        } else if (div.getDivideIntoStatement() != null) {
            DivideIntoStatement sub = div.getDivideIntoStatement();
            if (sub.getIntos() != null) {
                for (var into : sub.getIntos()) {
                    targets.add(callLabel(into.getGivingCall()));
                    resolveCallInto(into.getGivingCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
        } else if (dto.sourceFieldIds.isEmpty()) {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
        }

        if (div.getRemainder() != null) {
            if (div.getRemainder().getCtx() != null) {
                dto.remainder = CobolTextCleaner.cleanContextText(div.getRemainder().getCtx());
            }
            resolveCallInto(div.getRemainder().getRemainderCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
        }
        if (!targets.isEmpty()) dto.targets = targets;
        if (div.getOnSizeErrorPhrase() != null && div.getOnSizeErrorPhrase().getStatements() != null) {
            dto.onSizeErrorStatements = mapStatements(div.getOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (div.getNotOnSizeErrorPhrase() != null && div.getNotOnSizeErrorPhrase().getStatements() != null) {
            dto.notOnSizeErrorStatements = mapStatements(div.getNotOnSizeErrorPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapReadStatement(
            ReadStatement read,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "READ";
        dto.operation = "READ";
        if (read.getFileCall() != null) {
            dto.file = read.getFileCall().getName() != null
                    ? read.getFileCall().getName()
                    : CobolTextCleaner.cleanContextText(read.getFileCall().getCtx());
        }
        List<String> fdRecordIds = Collections.emptyList();
        SymbolContext symCtx = ACTIVE_CONTEXT.get();
        if (symCtx != null && dto.file != null) {
            List<String> found = symCtx.fileToRecordIds.get(dto.file.trim().toUpperCase());
            if (found != null) fdRecordIds = found;
        }
        if (read.getInto() != null) {
            if (read.getInto().getCtx() != null) {
                dto.into = CobolTextCleaner.cleanContextText(read.getInto().getCtx());
            }
            for (String fdRecId : fdRecordIds) {
                addUnique(dto.sourceFieldIds, fdRecId);
            }
            if (read.getInto().getIntoCall() != null) {
                resolveCallInto(read.getInto().getIntoCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
            } else if (dto.into != null) {
                addResolvedFieldIds(dto.into, nameToIdMap, dto.targetFieldIds);
            }
        } else {
            for (String fdRecId : fdRecordIds) {
                addUnique(dto.targetFieldIds, fdRecId);
            }
        }
        if (read.getKey() != null) {
            if (read.getKey().getCtx() != null) {
                dto.key = CobolTextCleaner.cleanContextText(read.getKey().getCtx());
            }
            if (read.getKey().getKeyCall() != null) {
                resolveCallInto(read.getKey().getKeyCall(), dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            } else if (dto.key != null) {
                addResolvedFieldIds(dto.key, nameToIdMap, dto.sourceFieldIds);
            }
        }
        if (read.getAtEnd() != null && read.getAtEnd().getStatements() != null) {
            dto.atEndStatements = mapStatements(read.getAtEnd().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (read.getNotAtEndPhrase() != null && read.getNotAtEndPhrase().getStatements() != null) {
            dto.notAtEndStatements = mapStatements(read.getNotAtEndPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (read.getInvalidKeyPhrase() != null && read.getInvalidKeyPhrase().getStatements() != null) {
            dto.invalidKeyStatements = mapStatements(read.getInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (read.getNotInvalidKeyPhrase() != null && read.getNotInvalidKeyPhrase().getStatements() != null) {
            dto.notInvalidKeyStatements = mapStatements(read.getNotInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapWriteStatement(
            WriteStatement write,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "WRITE";
        dto.operation = "WRITE";
        if (write.getRecordCall() != null) {
            dto.record = callLabel(write.getRecordCall());
            resolveCallInto(write.getRecordCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
        }
        if (write.getFrom() != null) {
            if (write.getFrom().getCtx() != null) {
                dto.fromExpr = CobolTextCleaner.cleanContextText(write.getFrom().getCtx());
            }
            if (write.getFrom().getFromValueStmt() != null) {
                resolveValueStmt(write.getFrom().getFromValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            } else if (dto.fromExpr != null) {
                addResolvedFieldIds(dto.fromExpr, nameToIdMap, dto.sourceFieldIds);
                extractLiteralsFromText(dto.fromExpr, dto.literalValues);
            }
        }
        if (write.getInvalidKeyPhrase() != null && write.getInvalidKeyPhrase().getStatements() != null) {
            dto.invalidKeyStatements = mapStatements(write.getInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (write.getNotInvalidKeyPhrase() != null && write.getNotInvalidKeyPhrase().getStatements() != null) {
            dto.notInvalidKeyStatements = mapStatements(write.getNotInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (write.getAtEndOfPagePhrase() != null && write.getAtEndOfPagePhrase().getStatements() != null) {
            dto.endOfPageStatements = mapStatements(write.getAtEndOfPagePhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (write.getNotAtEndOfPagePhrase() != null && write.getNotAtEndOfPagePhrase().getStatements() != null) {
            dto.notEndOfPageStatements = mapStatements(write.getNotAtEndOfPagePhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapRewriteStatement(
            RewriteStatement rewrite,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "REWRITE";
        dto.operation = "REWRITE";
        dto.expression = CobolTextCleaner.cleanContextText(rewrite.getCtx());
        if (rewrite.getRecordCall() != null) {
            dto.record = callLabel(rewrite.getRecordCall());
            resolveCallInto(rewrite.getRecordCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
        }
        if (rewrite.getFrom() != null) {
            if (rewrite.getFrom().getCtx() != null) {
                dto.fromExpr = CobolTextCleaner.cleanContextText(rewrite.getFrom().getCtx());
            }
            if (rewrite.getFrom().getFromCall() != null) {
                resolveCallInto(rewrite.getFrom().getFromCall(), dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            } else if (dto.fromExpr != null) {
                addResolvedFieldIds(dto.fromExpr, nameToIdMap, dto.sourceFieldIds);
            }
        }
        if (dto.targetFieldIds.isEmpty() && dto.sourceFieldIds.isEmpty()) {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.targetFieldIds);
        }
        if (rewrite.getInvalidKeyPhrase() != null && rewrite.getInvalidKeyPhrase().getStatements() != null) {
            dto.invalidKeyStatements = mapStatements(rewrite.getInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (rewrite.getNotInvalidKeyPhrase() != null && rewrite.getNotInvalidKeyPhrase().getStatements() != null) {
            dto.notInvalidKeyStatements = mapStatements(rewrite.getNotInvalidKeyPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapSetStatement(
            SetStatement setStmt,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "SET";
        dto.operation = "SET";
        dto.expression = CobolTextCleaner.cleanContextText(setStmt.getCtx());
        List<String> targets = new ArrayList<>();

        if (setStmt.getSetTos() != null && !setStmt.getSetTos().isEmpty()) {
            for (SetTo st : setStmt.getSetTos()) {
                if (st.getValues() != null) {
                    for (var val : st.getValues()) {
                        if (val.getValueStmt() != null) {
                            resolveValueStmt(val.getValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                        } else if (val.getValueType() != null) {
                            addUnique(dto.literalValues, val.getValueType().name());
                        }
                    }
                }
                if (st.getTos() != null) {
                    for (var to : st.getTos()) {
                        targets.add(callLabel(to.getToCall()));
                        resolveCallInto(to.getToCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                    }
                }
            }
        } else if (setStmt.getSetBy() != null) {
            var sb = setStmt.getSetBy();
            if (sb.getBy() != null && sb.getBy().getByValueStmt() != null) {
                resolveValueStmt(sb.getBy().getByValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            }
            if (sb.getTos() != null) {
                for (var to : sb.getTos()) {
                    targets.add(callLabel(to.getToCall()));
                    resolveCallInto(to.getToCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
        } else {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.targetFieldIds);
        }
        if (!targets.isEmpty()) dto.targets = targets;
    }

    private static void mapStringStatement(
            StringStatement strStmt,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "STRING";
        dto.operation = "STRING";
        dto.expression = CobolTextCleaner.cleanContextText(strStmt.getCtx());
        if (strStmt.getSendings() != null) {
            for (Sendings sendings : strStmt.getSendings()) {
                if (sendings.getSendingValueStmts() != null) {
                    for (ValueStmt vs : sendings.getSendingValueStmts()) {
                        resolveValueStmt(vs, dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                    }
                }
                if (sendings.getDelimitedByPhrase() != null && sendings.getDelimitedByPhrase().getCtx() != null) {
                    String delimTxt = CobolTextCleaner.cleanContextText(sendings.getDelimitedByPhrase().getCtx());
                    addResolvedFieldIds(delimTxt, nameToIdMap, dto.sourceFieldIds);
                    extractLiteralsFromText(delimTxt, dto.literalValues);
                }
            }
        }
        if (strStmt.getIntoPhrase() != null && strStmt.getIntoPhrase().getIntoCall() != null) {
            Call intoCall = strStmt.getIntoPhrase().getIntoCall();
            dto.into = callLabel(intoCall);
            dto.targets = Collections.singletonList(dto.into);
            resolveCallInto(intoCall, dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
        }
        if (strStmt.getWithPointerPhrase() != null && strStmt.getWithPointerPhrase().getPointerCall() != null) {
            resolveCallInto(strStmt.getWithPointerPhrase().getPointerCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
        }
        if (dto.sourceFieldIds.isEmpty() && dto.targetFieldIds.isEmpty()) {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
        }
        if (strStmt.getOnOverflowPhrase() != null && strStmt.getOnOverflowPhrase().getStatements() != null) {
            dto.onOverflowStatements = mapStatements(strStmt.getOnOverflowPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (strStmt.getNotOnOverflowPhrase() != null && strStmt.getNotOnOverflowPhrase().getStatements() != null) {
            dto.notOnOverflowStatements = mapStatements(strStmt.getNotOnOverflowPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapUnstringStatement(
            UnstringStatement unstr,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "UNSTRING";
        dto.operation = "UNSTRING";
        dto.expression = CobolTextCleaner.cleanContextText(unstr.getCtx());
        List<String> targets = new ArrayList<>();

        if (unstr.getSending() != null) {
            if (unstr.getSending().getSendingCall() != null) {
                resolveCallInto(unstr.getSending().getSendingCall(), dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            }
            if (unstr.getSending().getDelimitedByPhrase() != null && unstr.getSending().getDelimitedByPhrase().getCtx() != null) {
                String dTxt = CobolTextCleaner.cleanContextText(unstr.getSending().getDelimitedByPhrase().getCtx());
                addResolvedFieldIds(dTxt, nameToIdMap, dto.sourceFieldIds);
                extractLiteralsFromText(dTxt, dto.literalValues);
            }
        }
        if (unstr.getIntoPhrase() != null && unstr.getIntoPhrase().getIntos() != null) {
            for (Into into : unstr.getIntoPhrase().getIntos()) {
                if (into.getIntoCall() != null) {
                    targets.add(callLabel(into.getIntoCall()));
                    resolveCallInto(into.getIntoCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
                if (into.getDelimiterIn() != null && into.getDelimiterIn().getDelimiterInCall() != null) {
                    resolveCallInto(into.getDelimiterIn().getDelimiterInCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
                if (into.getCountIn() != null && into.getCountIn().getCountInCall() != null) {
                    resolveCallInto(into.getCountIn().getCountInCall(), dto, dto.targetFieldIds, false, entryToIdMap, nameToIdMap);
                }
            }
        }
        if (unstr.getTallyingPhrase() != null && unstr.getTallyingPhrase().getTallyCountDataItemCall() != null) {
            resolveCallInto(unstr.getTallyingPhrase().getTallyCountDataItemCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
        }
        if (unstr.getWithPointerPhrase() != null && unstr.getWithPointerPhrase().getPointerCall() != null) {
            resolveCallInto(unstr.getWithPointerPhrase().getPointerCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
        }
        if (!targets.isEmpty()) dto.targets = targets;
        if (dto.sourceFieldIds.isEmpty() && dto.targetFieldIds.isEmpty()) {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
        }
        if (unstr.getOnOverflowPhrase() != null && unstr.getOnOverflowPhrase().getStatements() != null) {
            dto.onOverflowStatements = mapStatements(unstr.getOnOverflowPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (unstr.getNotOnOverflowPhrase() != null && unstr.getNotOnOverflowPhrase().getStatements() != null) {
            dto.notOnOverflowStatements = mapStatements(unstr.getNotOnOverflowPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
    }

    private static void mapInspectStatement(
            InspectStatement inspect,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "INSPECT";
        dto.operation = "INSPECT";
        dto.expression = CobolTextCleaner.cleanContextText(inspect.getCtx());

        boolean mutatesInspectedItem = inspect.getReplacing() != null
                || inspect.getConverting() != null
                || inspect.getTallyingReplacing() != null;

        if (inspect.getDataItemCall() != null) {
            if (mutatesInspectedItem) {
                resolveCallInto(inspect.getDataItemCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
            } else {
                resolveCallInto(inspect.getDataItemCall(), dto, dto.sourceFieldIds, false, entryToIdMap, nameToIdMap);
            }
        }
        if (inspect.getTallying() != null && inspect.getTallying().getFors() != null) {
            for (var f : inspect.getTallying().getFors()) {
                resolveInspectFor(f, dto, entryToIdMap, nameToIdMap);
            }
        }
        if (inspect.getReplacing() != null) {
            resolveInspectReplacing(inspect.getReplacing(), dto, entryToIdMap, nameToIdMap);
        }
        if (inspect.getConverting() != null) {
            resolveValueStmt(inspect.getConverting().getFromValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            if (inspect.getConverting().getTo() != null) {
                resolveValueStmt(inspect.getConverting().getTo().getToValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
            }
            resolveInspectBeforeAfter(inspect.getConverting().getBeforeAfterPhrases(), dto, entryToIdMap, nameToIdMap);
        }
        if (inspect.getTallyingReplacing() != null) {
            if (inspect.getTallyingReplacing().getFors() != null) {
                for (var f : inspect.getTallyingReplacing().getFors()) {
                    resolveInspectFor(f, dto, entryToIdMap, nameToIdMap);
                }
            }
            if (inspect.getTallyingReplacing().getReplacings() != null) {
                for (var rep : inspect.getTallyingReplacing().getReplacings()) {
                    resolveInspectReplacing(rep, dto, entryToIdMap, nameToIdMap);
                }
            }
        }
        if (dto.sourceFieldIds.isEmpty() && dto.targetFieldIds.isEmpty()) {
            addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
        }
    }

    private static void resolveInspectFor(
            io.proleap.cobol.asg.metamodel.procedure.inspect.For f,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        if (f == null) return;
        if (f.getTallyCountDataItemCall() != null) {
            resolveCallInto(f.getTallyCountDataItemCall(), dto, dto.targetFieldIds, true, entryToIdMap, nameToIdMap);
        }
        if (f.getAllLeadingPhrase() != null) {
            for (var alp : f.getAllLeadingPhrase()) {
                if (alp.getAllLeadings() != null) {
                    for (AllLeading al : alp.getAllLeadings()) {
                        resolveValueStmt(al.getPatternDataItemValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                        resolveInspectBeforeAfter(al.getBeforeAfterPhrases(), dto, entryToIdMap, nameToIdMap);
                    }
                }
            }
        }
        if (f.getCharacters() != null) {
            for (var ch : f.getCharacters()) {
                resolveInspectBeforeAfter(ch.getBeforeAfterPhrases(), dto, entryToIdMap, nameToIdMap);
            }
        }
    }

    private static void resolveInspectReplacing(
            io.proleap.cobol.asg.metamodel.procedure.inspect.Replacing rep,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        if (rep == null) return;
        if (rep.getAllLeadings() != null) {
            for (ReplacingAllLeadings rals : rep.getAllLeadings()) {
                if (rals.getAllLeadings() != null) {
                    for (ReplacingAllLeading ral : rals.getAllLeadings()) {
                        resolveValueStmt(ral.getPatternDataItemValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                        if (ral.getBy() != null) {
                            resolveValueStmt(ral.getBy().getByValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                        }
                        resolveInspectBeforeAfter(ral.getBeforeAfterPhrases(), dto, entryToIdMap, nameToIdMap);
                    }
                }
            }
        }
        if (rep.getCharacters() != null) {
            for (ReplacingCharacters rc : rep.getCharacters()) {
                if (rc.getBy() != null) {
                    resolveValueStmt(rc.getBy().getByValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                }
                resolveInspectBeforeAfter(rc.getBeforeAfterPhrases(), dto, entryToIdMap, nameToIdMap);
            }
        }
    }

    private static void resolveInspectBeforeAfter(
            List<BeforeAfterPhrase> phrases,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        if (phrases == null) return;
        for (BeforeAfterPhrase bap : phrases) {
            resolveValueStmt(bap.getDataItemValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
        }
    }

    private static void mapSearchStatement(
            SearchStatement search,
            IrModel.StatementDto dto,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        dto.type = "SEARCH";
        dto.operation = "SEARCH";
        dto.expression = CobolTextCleaner.cleanContextText(search.getCtx());
        addResolvedFieldIds(dto.expression, nameToIdMap, dto.sourceFieldIds);
        if (search.getAtEndPhrase() != null && search.getAtEndPhrase().getStatements() != null) {
            dto.atEndStatements = mapStatements(search.getAtEndPhrase().getStatements(), entryToIdMap, nameToIdMap);
        }
        if (search.getWhenPhrases() != null) {
            dto.searchWhenBranches = new ArrayList<>();
            for (var wp : search.getWhenPhrases()) {
                IrModel.SearchWhenBranchDto branch = new IrModel.SearchWhenBranchDto();
                if (wp.getCondition() != null && wp.getCondition().getCtx() != null) {
                    branch.condition = CobolTextCleaner.cleanContextText(wp.getCondition().getCtx());
                    addResolvedFieldIds(branch.condition, nameToIdMap, dto.sourceFieldIds);
                    extractLiteralsFromText(branch.condition, dto.literalValues);
                }
                if (wp.getStatements() != null) {
                    branch.statements = mapStatements(wp.getStatements(), entryToIdMap, nameToIdMap);
                    if (branch.statements == null) branch.statements = new ArrayList<>();
                }
                dto.searchWhenBranches.add(branch);
            }
        }
    }

    private static List<IrModel.StatementDto> mapStatements(
            List<Statement> stmts,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        if (stmts == null || stmts.isEmpty()) return null;
        List<IrModel.StatementDto> result = new ArrayList<>();
        for (Statement s : stmts) {
            IrModel.StatementDto mapped = mapStatement(s, entryToIdMap, nameToIdMap);
            if (mapped != null) result.add(mapped);
        }
        return result.isEmpty() ? null : result;
    }

    private static String callLabel(Call call) {
        if (call == null) return "";
        if (call.getCtx() != null) {
            return CobolTextCleaner.cleanContextText(call.getCtx());
        }
        return call.getName() != null ? call.getName() : "";
    }

    private static void resolveCallInto(
            Call call,
            IrModel.StatementDto dto,
            List<String> destList,
            boolean alsoAddToSources,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        if (call == null) return;
        Call unwrapped = call.unwrap() != null ? call.unwrap() : call;
        SymbolContext symCtx = ACTIVE_CONTEXT.get();

        // Check Condition-88 first when unwrapped points to a DataDescriptionEntryCondition
        if (unwrapped instanceof DataDescriptionEntryCall) {
            DataDescriptionEntry dde = ((DataDescriptionEntryCall) unwrapped).getDataDescriptionEntry();
            if (dde != null && symCtx != null && symCtx.conditionByEntry.containsKey(dde)) {
                IrModel.Condition88Dto c88 = symCtx.conditionByEntry.get(dde);
                recordCondition88Usage(c88, dto, destList, alsoAddToSources);
                return;
            }
        }

        // Walk subscripts on TableCall (subscripts always contribute read dependencies)
        if (unwrapped instanceof TableCall) {
            TableCall tc = (TableCall) unwrapped;
            if (tc.getSubscripts() != null) {
                for (Subscript sub : tc.getSubscripts()) {
                    resolveValueStmt(sub.getSubscriptValueStmt(), dto, dto.sourceFieldIds, true, entryToIdMap, nameToIdMap);
                }
            }
        }

        String fid = resolveFieldId(call, entryToIdMap, nameToIdMap);
        if (fid != null) {
            addUnique(destList, fid);
            if (alsoAddToSources) {
                addUnique(dto.sourceFieldIds, fid);
            }
        }

        // Fallback Condition-88 detection by name
        if (symCtx != null) {
            String rawCtx = call.getCtx() != null ? CobolTextCleaner.cleanContextText(call.getCtx()) : call.getName();
            IrModel.Condition88Dto c88 = lookupConditionByText(rawCtx, symCtx);
            if (c88 != null) {
                recordCondition88Usage(c88, dto, destList, alsoAddToSources);
            }
        }

        // Check for reference modification: FIELD(offset:length)
        if (call.getCtx() != null) {
            String rawText = CobolTextCleaner.cleanContextText(call.getCtx());
            Matcher m = REF_MOD_PATTERN.matcher(rawText);
            if (m.matches()) {
                String offsetExpr = m.group(2).trim();
                String lengthExpr = m.group(3) != null ? m.group(3).trim() : "";
                String fieldName = call.getName() != null ? call.getName() : m.group(1);
                addUniqueRefMod(dto.refModifications, new IrModel.RefModDto(fid, fieldName, offsetExpr, lengthExpr));
                addResolvedFieldIds(offsetExpr, nameToIdMap, dto.sourceFieldIds);
                if (!lengthExpr.isEmpty()) {
                    addResolvedFieldIds(lengthExpr, nameToIdMap, dto.sourceFieldIds);
                }
            }
        }
    }

    private static IrModel.Condition88Dto lookupConditionByText(String text, SymbolContext symCtx) {
        if (text == null || symCtx == null) return null;
        String qKey = normalizeQualifiedPath(text);
        if (qKey != null && symCtx.conditionByName.containsKey(qKey)) {
            return symCtx.conditionByName.get(qKey);
        }
        String simple = text.trim().toUpperCase();
        return symCtx.conditionByName.get(simple);
    }

    private static void recordCondition88Usage(
            IrModel.Condition88Dto c88,
            IrModel.StatementDto dto,
            List<String> destList,
            boolean alsoAddToSources) {
        if (c88 == null) return;
        if (c88.parentFieldId != null) {
            addUnique(destList, c88.parentFieldId);
            if (alsoAddToSources) {
                addUnique(dto.sourceFieldIds, c88.parentFieldId);
            }
        }
        if (c88.name != null && !c88.name.trim().isEmpty()) {
            addUnique(dto.condition88Names, c88.name.trim());
        }
        if (c88.values != null) {
            for (String v : c88.values) {
                addUnique(dto.literalValues, v);
            }
        }
    }

    private static void resolveValueStmt(
            ValueStmt vs,
            IrModel.StatementDto dto,
            List<String> fieldDestList,
            boolean extractLiterals,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {
        if (vs == null) return;

        if (vs instanceof CallValueStmt) {
            resolveCallInto(((CallValueStmt) vs).getCall(), dto, fieldDestList, false, entryToIdMap, nameToIdMap);
        } else if (vs instanceof LiteralValueStmt) {
            if (extractLiterals) {
                LiteralValueStmt lv = (LiteralValueStmt) vs;
                String litRaw = null;
                if (lv.getLiteral() != null && lv.getLiteral().getCtx() != null) {
                    litRaw = CobolTextCleaner.cleanContextText(lv.getLiteral().getCtx());
                } else if (lv.getCtx() != null) {
                    litRaw = CobolTextCleaner.cleanContextText(lv.getCtx());
                }
                if (litRaw != null && !litRaw.isEmpty()) {
                    addUnique(dto.literalValues, CobolTextCleaner.cleanValue(litRaw));
                }
            }
        } else if (vs instanceof Basis) {
            resolveValueStmt(((Basis) vs).getBasisValueStmt(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof Power) {
            resolveValueStmt(((Power) vs).getBasis(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof Powers) {
            Powers ps = (Powers) vs;
            resolveValueStmt(ps.getBasis(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            if (ps.getPowers() != null) {
                for (Power p : ps.getPowers()) {
                    resolveValueStmt(p, dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
                }
            }
        } else if (vs instanceof MultDiv) {
            resolveValueStmt(((MultDiv) vs).getPowers(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof MultDivs) {
            MultDivs mds = (MultDivs) vs;
            resolveValueStmt(mds.getPowers(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            if (mds.getMultDivs() != null) {
                for (MultDiv md : mds.getMultDivs()) {
                    resolveValueStmt(md, dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
                }
            }
        } else if (vs instanceof PlusMinus) {
            resolveValueStmt(((PlusMinus) vs).getMultDivs(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof ArithmeticValueStmt) {
            ArithmeticValueStmt avs = (ArithmeticValueStmt) vs;
            resolveValueStmt(avs.getMultDivs(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            if (avs.getPlusMinus() != null) {
                for (PlusMinus pm : avs.getPlusMinus()) {
                    resolveValueStmt(pm, dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
                }
            }
        } else if (vs instanceof ConditionNameReference) {
            ConditionNameReference cnr = (ConditionNameReference) vs;
            if (cnr.getConditionCall() != null) {
                resolveCallInto(cnr.getConditionCall(), dto, fieldDestList, false, entryToIdMap, nameToIdMap);
            }
            if (cnr.getConditionNameSubscriptReferences() != null) {
                for (var sr : cnr.getConditionNameSubscriptReferences()) {
                    resolveValueStmt(sr, dto, dto.sourceFieldIds, extractLiterals, entryToIdMap, nameToIdMap);
                }
            }
        } else if (vs instanceof ConditionValueStmt) {
            ConditionValueStmt cv = (ConditionValueStmt) vs;
            resolveValueStmt(cv.getCombinableCondition(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            if (cv.getAndOrConditions() != null) {
                for (AndOrCondition aoc : cv.getAndOrConditions()) {
                    resolveValueStmt(aoc, dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
                }
            }
        } else if (vs instanceof CombinableCondition) {
            resolveValueStmt(((CombinableCondition) vs).getSimpleCondition(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof SimpleCondition) {
            SimpleCondition sc = (SimpleCondition) vs;
            resolveValueStmt(sc.getConditionNameReference(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            resolveValueStmt(sc.getRelationCondition(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            resolveValueStmt(sc.getClassCondition(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            resolveValueStmt(sc.getCondition(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof RelationConditionValueStmt) {
            RelationConditionValueStmt rc = (RelationConditionValueStmt) vs;
            resolveValueStmt(rc.getArithmeticComparison(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            resolveValueStmt(rc.getCombinedComparison(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            resolveValueStmt(rc.getSignCondition(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof ArithmeticComparison) {
            ArithmeticComparison ac = (ArithmeticComparison) vs;
            resolveValueStmt(ac.getArithmeticExpressionLeft(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            resolveValueStmt(ac.getArithmeticExpressionRight(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof CombinedComparison) {
            CombinedComparison cc = (CombinedComparison) vs;
            resolveValueStmt(cc.getArithmeticExpression(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            resolveValueStmt(cc.getCombinedCondition(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof CombinedCondition) {
            CombinedCondition cc = (CombinedCondition) vs;
            if (cc.getArithmeticExpressions() != null) {
                for (var expr : cc.getArithmeticExpressions()) {
                    resolveValueStmt(expr, dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
                }
            }
        } else if (vs instanceof SignCondition) {
            resolveValueStmt(((SignCondition) vs).getArithmeticExpression(), dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
        } else if (vs instanceof ClassCondition) {
            ClassCondition cc = (ClassCondition) vs;
            if (cc.getIdentifierCall() != null) {
                resolveCallInto(cc.getIdentifierCall(), dto, fieldDestList, false, entryToIdMap, nameToIdMap);
            }
        }

        if (vs.getSubValueStmts() != null) {
            for (ValueStmt sub : vs.getSubValueStmts()) {
                resolveValueStmt(sub, dto, fieldDestList, extractLiterals, entryToIdMap, nameToIdMap);
            }
        }
    }

    public static String resolveFieldId(
            Call call,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {

        if (call == null) return null;
        Call unwrapped = call.unwrap() != null ? call.unwrap() : call;
        if (unwrapped instanceof DataDescriptionEntryCall && entryToIdMap != null) {
            DataDescriptionEntry dde = ((DataDescriptionEntryCall) unwrapped).getDataDescriptionEntry();
            if (dde != null && entryToIdMap.containsKey(dde)) {
                return entryToIdMap.get(dde);
            }
        }
        if (nameToIdMap != null) {
            if (call.getCtx() != null) {
                String ctxText = CobolTextCleaner.cleanContextText(call.getCtx());
                String qId = resolveQualifiedOrSimpleId(ctxText, nameToIdMap);
                if (qId != null) {
                    return qId;
                }
            }
            String name = call.getName();
            if (name != null && nameToIdMap.containsKey(name.toUpperCase().trim())) {
                return nameToIdMap.get(name.toUpperCase().trim());
            }
        }
        return null;
    }

    private static String normalizeQualifiedPath(String text) {
        if (text == null) return null;
        String cleaned = text.replaceAll("\\([^)]*\\)", "").trim();
        if (!cleaned.toUpperCase().contains(" OF ") && !cleaned.toUpperCase().contains(" IN ")) {
            return null;
        }
        String[] parts = cleaned.split("(?i)\\s+(?:OF|IN)\\s+");
        if (parts.length < 2) return null;
        StringBuilder sb = new StringBuilder();
        for (int i = parts.length - 1; i >= 0; i--) {
            String part = parts[i].trim().toUpperCase();
            if (part.isEmpty()) continue;
            if (sb.length() > 0) sb.append('.');
            sb.append(part);
        }
        return sb.toString();
    }

    private static String resolveQualifiedOrSimpleId(String text, Map<String, String> nameToIdMap) {
        if (text == null || nameToIdMap == null) return null;
        String upper = text.replaceAll("\\([^)]*\\)", "").trim().toUpperCase();
        String qPath = normalizeQualifiedPath(upper);
        if (qPath != null) {
            if (nameToIdMap.containsKey(qPath)) {
                return nameToIdMap.get(qPath);
            }
            String suffix = "." + qPath;
            for (Map.Entry<String, String> e : nameToIdMap.entrySet()) {
                if (e.getKey().endsWith(suffix)) {
                    return e.getValue();
                }
            }
        }
        if (nameToIdMap.containsKey(upper)) {
            return nameToIdMap.get(upper);
        }
        return null;
    }

    public static void addResolvedFieldIds(
            String text,
            Map<String, String> nameToIdMap,
            List<String> targetList) {

        if (text == null || nameToIdMap == null || targetList == null) return;
        String clean = text.trim();
        if (clean.isEmpty() || clean.startsWith("'") || clean.startsWith("\"")) return;

        // 1. Resolve any qualified "FIELD OF PARENT" chains first before stripping to tokens
        Matcher qm = QUALIFIED_CHAIN_PATTERN.matcher(clean);
        StringBuffer remaining = new StringBuffer();
        while (qm.find()) {
            String chain = qm.group(1);
            String qid = resolveQualifiedOrSimpleId(chain, nameToIdMap);
            if (qid != null) {
                addUnique(targetList, qid);
                qm.appendReplacement(remaining, " ");
            } else {
                qm.appendReplacement(remaining, Matcher.quoteReplacement(chain));
            }
        }
        qm.appendTail(remaining);

        // 2. Strip quoted string literals so words inside quotes are not mistaken for field names
        String withoutQuotes = QUOTED_LITERAL_PATTERN.matcher(remaining.toString()).replaceAll(" ");

        String[] tokens = withoutQuotes.split("[^a-zA-Z0-9_-]+");
        for (String token : tokens) {
            String t = token.toUpperCase().trim();
            if (t.isEmpty() || t.matches("^-?[0-9]+(\\.[0-9]+)?$")) continue;
            if (nameToIdMap.containsKey(t)) {
                addUnique(targetList, nameToIdMap.get(t));
            }
        }
    }

    private static void extractLiteralsFromText(String text, List<String> literalValues) {
        if (text == null || text.trim().isEmpty() || literalValues == null) return;
        Matcher m = QUOTED_LITERAL_PATTERN.matcher(text);
        StringBuffer remainder = new StringBuffer();
        while (m.find()) {
            String val = m.group(1) != null ? m.group(1).replace("''", "'") : m.group(2).replace("\"\"", "\"");
            addUnique(literalValues, val);
            m.appendReplacement(remainder, " ");
        }
        m.appendTail(remainder);

        for (String tok : remainder.toString().split("[^a-zA-Z0-9.+_-]+")) {
            String t = tok.trim();
            if (t.isEmpty()) continue;
            String up = t.toUpperCase();
            if (FIGURATIVE_LITERALS.contains(up)) {
                addUnique(literalValues, up);
            } else if (t.matches("^[+-]?(?:\\d+(?:\\.\\d+)?|\\.\\d+)$")) {
                addUnique(literalValues, t);
            }
        }
    }

    private static void addUnique(List<String> list, String value) {
        if (list != null && value != null && !list.contains(value)) {
            list.add(value);
        }
    }

    private static void addUniqueRefMod(List<IrModel.RefModDto> list, IrModel.RefModDto item) {
        if (list == null || item == null) return;
        for (IrModel.RefModDto existing : list) {
            if (Objects.equals(existing.fieldId, item.fieldId)
                    && Objects.equals(existing.fieldName, item.fieldName)
                    && Objects.equals(existing.offsetExpr, item.offsetExpr)
                    && Objects.equals(existing.lengthExpr, item.lengthExpr)) {
                return;
            }
        }
        list.add(item);
    }

    public static void mapPerformType(
            PerformType type,
            IrModel.StatementDto dto,
            Map<String, String> nameToIdMap) {

        if (type == null || dto == null) return;
        if (type.getPerformTypeType() != null) {
            dto.performType = type.getPerformTypeType().name();
        }
        if (type.getTimes() != null && type.getTimes().getCtx() != null) {
            dto.timesExpr = CobolTextCleaner.cleanContextText(type.getTimes().getCtx());
            addResolvedFieldIds(dto.timesExpr, nameToIdMap, dto.sourceFieldIds);
        }
        if (type.getUntil() != null && type.getUntil().getCtx() != null) {
            dto.untilCondition = CobolTextCleaner.cleanContextText(type.getUntil().getCtx());
            addResolvedFieldIds(dto.untilCondition, nameToIdMap, dto.sourceFieldIds);
            extractLiteralsFromText(dto.untilCondition, dto.literalValues);
        }
        if (type.getVarying() != null && type.getVarying().getCtx() != null) {
            dto.varyingExpr = CobolTextCleaner.cleanContextText(type.getVarying().getCtx());
            addResolvedFieldIds(dto.varyingExpr, nameToIdMap, dto.sourceFieldIds);
        }
    }
}
