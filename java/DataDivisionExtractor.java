import io.proleap.cobol.CobolParser.*;
import io.proleap.cobol.asg.metamodel.call.*;
import io.proleap.cobol.asg.metamodel.data.DataDivision;
import io.proleap.cobol.asg.metamodel.data.datadescription.*;
import io.proleap.cobol.asg.metamodel.data.file.FileDescriptionEntry;
import io.proleap.cobol.asg.metamodel.data.file.FileSection;
import io.proleap.cobol.asg.metamodel.data.linkage.LinkageSection;
import io.proleap.cobol.asg.metamodel.data.localstorage.LocalStorageSection;
import io.proleap.cobol.asg.metamodel.data.workingstorage.WorkingStorageSection;

import java.util.*;

/**
 * Extracts Data Division sections, builds field hierarchies, and computes exact memory layouts.
 */
public class DataDivisionExtractor {

    public static void extractDataDivision(
            DataDivision dataDiv,
            IrModel.DataDictionaryDto dict,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {

        if (dataDiv == null) return;

        // Working-Storage Section (Contiguous sequential memory offsets across 01 levels)
        WorkingStorageSection ws = dataDiv.getWorkingStorageSection();
        if (ws != null && ws.getRootDataDescriptionEntries() != null) {
            for (DataDescriptionEntry root : ws.getRootDataDescriptionEntries()) {
                if (root instanceof DataDescriptionEntryExecSql) {
                    recordDataSqlBlock((DataDescriptionEntryExecSql) root, "WORKING_STORAGE", dict);
                    continue;
                }
                IrModel.DataFieldDto f = mapDataField(root, null, "WORKING_STORAGE", dict);
                if (f != null) dict.workingStorageSection.add(f);
            }
            dict.workingStorageBytes = computeMemoryLayout(dict.workingStorageSection, "WS", true, entryToIdMap, nameToIdMap);
        }

        // Linkage Section (Each 01 parameter has its own base offset 0)
        LinkageSection ls = dataDiv.getLinkageSection();
        if (ls != null && ls.getRootDataDescriptionEntries() != null) {
            for (DataDescriptionEntry root : ls.getRootDataDescriptionEntries()) {
                if (root instanceof DataDescriptionEntryExecSql) {
                    recordDataSqlBlock((DataDescriptionEntryExecSql) root, "LINKAGE", dict);
                    continue;
                }
                IrModel.DataFieldDto f = mapDataField(root, null, "LINKAGE", dict);
                if (f != null) dict.linkageSection.add(f);
            }
            computeMemoryLayout(dict.linkageSection, "LK", false, entryToIdMap, nameToIdMap);
        }

        // Local-Storage Section (Contiguous stack memory offsets across 01 levels)
        LocalStorageSection lss = dataDiv.getLocalStorageSection();
        if (lss != null && lss.getRootDataDescriptionEntries() != null) {
            for (DataDescriptionEntry root : lss.getRootDataDescriptionEntries()) {
                if (root instanceof DataDescriptionEntryExecSql) {
                    recordDataSqlBlock((DataDescriptionEntryExecSql) root, "LOCAL_STORAGE", dict);
                    continue;
                }
                IrModel.DataFieldDto f = mapDataField(root, null, "LOCAL_STORAGE", dict);
                if (f != null) dict.localStorageSection.add(f);
            }
            computeMemoryLayout(dict.localStorageSection, "LS", true, entryToIdMap, nameToIdMap);
        }

        // File Section (FDs and their records share the FD buffer starting at offset 0)
        Map<String, IrModel.FileControlEntryDto> fcBySelect = new HashMap<>();
        for (IrModel.FileControlEntryDto fc : dict.fileControls) {
            if (fc.selectName != null && !fc.selectName.trim().isEmpty()) {
                fcBySelect.put(fc.selectName.trim().toUpperCase(), fc);
            }
        }

        FileSection fs = dataDiv.getFileSection();
        if (fs != null && fs.getFileDescriptionEntries() != null) {
            for (FileDescriptionEntry fd : fs.getFileDescriptionEntries()) {
                IrModel.FileDescriptionDto fdDto = new IrModel.FileDescriptionDto();
                fdDto.name = fd.getName();
                fdDto.location = new IrModel.SourceLocationDto(fd.getCtx());
                if (fd.getFileControlEntry() != null) {
                    fdDto.selectName = fd.getFileControlEntry().getName();
                } else if (fdDto.name != null && fcBySelect.containsKey(fdDto.name.trim().toUpperCase())) {
                    fdDto.selectName = fdDto.name;
                }
                if (fdDto.selectName != null) {
                    IrModel.FileControlEntryDto fc = fcBySelect.get(fdDto.selectName.trim().toUpperCase());
                    if (fc != null) {
                        fdDto.assignTo = fc.assignTo;
                    }
                }
                if (fd.getRootDataDescriptionEntries() != null) {
                    for (DataDescriptionEntry root : fd.getRootDataDescriptionEntries()) {
                        if (root instanceof DataDescriptionEntryExecSql) {
                            recordDataSqlBlock((DataDescriptionEntryExecSql) root, "FILE_SECTION", dict);
                            continue;
                        }
                        IrModel.DataFieldDto f = mapDataField(root, null, "FILE_SECTION", dict);
                        if (f != null) fdDto.records.add(f);
                    }
                    computeMemoryLayout(fdDto.records, "FD_" + fd.getName().replaceAll("[^a-zA-Z0-9_-]", "_"), false, entryToIdMap, nameToIdMap);
                }
                dict.fileSection.add(fdDto);
            }
        }
    }

    private static void recordDataSqlBlock(
            DataDescriptionEntryExecSql sqlEntry,
            String sectionName,
            IrModel.DataDictionaryDto dict) {
        if (sqlEntry == null || dict == null) return;
        IrModel.DataSqlBlockDto block = new IrModel.DataSqlBlockDto();
        String raw = sqlEntry.getExecSqlText() != null
                ? sqlEntry.getExecSqlText()
                : CobolTextCleaner.cleanContextText(sqlEntry.getCtx());
        if (raw != null) {
            raw = raw.replace("*>EXECSQL", "").replace("}", "").replaceAll("\\s+", " ").trim();
        }
        block.rawSql = raw != null ? raw : "";
        block.section = sectionName;
        block.location = new IrModel.SourceLocationDto(sqlEntry.getCtx());
        dict.sqlDeclarations.add(block);
    }

    public static IrModel.DataFieldDto mapDataField(DataDescriptionEntry entry, String parentUsage) {
        return mapDataField(entry, parentUsage, "WORKING_STORAGE", null);
    }

    public static IrModel.DataFieldDto mapDataField(
            DataDescriptionEntry entry,
            String parentUsage,
            String sectionName,
            IrModel.DataDictionaryDto dict) {
        if (entry == null) return null;
        if (entry instanceof DataDescriptionEntryExecSql) {
            recordDataSqlBlock((DataDescriptionEntryExecSql) entry, sectionName, dict);
            return null;
        }

        IrModel.DataFieldDto dto = new IrModel.DataFieldDto();
        dto.asgEntry = entry;
        dto.name = entry.getName() != null ? entry.getName() : "FILLER";
        dto.level = entry.getLevelNumber() != null ? entry.getLevelNumber() : 1;
        dto.location = new IrModel.SourceLocationDto(entry.getCtx());

        if (entry instanceof DataDescriptionEntryGroup) {
            DataDescriptionEntryGroup group = (DataDescriptionEntryGroup) entry;

            if (group.getPictureClause() != null) {
                dto.pic = group.getPictureClause().getPictureString();
            }
            if (group.getUsageClause() != null && group.getUsageClause().getUsageClauseType() != null) {
                dto.usage = group.getUsageClause().getUsageClauseType().name();
            } else if (parentUsage != null) {
                dto.usage = parentUsage;
            } else {
                dto.usage = "DISPLAY";
            }
            if (group.getValueClause() != null && group.getValueClause().getCtx() != null) {
                dto.value = CobolTextCleaner.cleanValue(CobolTextCleaner.cleanContextText(group.getValueClause().getCtx()));
            }
            if (group.getRedefinesClause() != null) {
                if (group.getRedefinesClause().getRedefinesCall() != null) {
                    dto.redefines = group.getRedefinesClause().getRedefinesCall().getName();
                } else if (group.getRedefinesClause().getCtx() != null) {
                    dto.redefines = CobolTextCleaner.cleanRedefines(CobolTextCleaner.cleanContextText(group.getRedefinesClause().getCtx()));
                }
            }
            if (group.getSignClause() != null && group.getSignClause().isSeparate()) {
                dto.isSignSeparate = true;
            }
            if (group.getFiller() != null && group.getFiller()) {
                dto.isFiller = true;
            }
            if (group.getJustifiedClause() != null) {
                dto.isJustified = true;
            }
            if (group.getBlankWhenZeroClause() != null) {
                dto.isBlankWhenZero = true;
            }
            if (group.getSynchronizedClause() != null) {
                dto.isSynchronized = true;
            }

            // OCCURS clause
            if (group.getOccursClauses() != null && !group.getOccursClauses().isEmpty()) {
                OccursClause occurs = group.getOccursClauses().get(0);
                Integer fromVal = null;
                if (occurs.getFrom() != null && occurs.getFrom().getCtx() != null) {
                    try {
                        fromVal = Integer.parseInt(occurs.getFrom().getCtx().getText().trim());
                    } catch (NumberFormatException ignored) {}
                }
                Integer toVal = null;
                if (occurs.getTo() != null && occurs.getTo().getValue() != null) {
                    toVal = occurs.getTo().getValue().intValue();
                } else if (occurs.getTo() != null && occurs.getTo().getCtx() != null) {
                    try {
                        toVal = Integer.parseInt(occurs.getTo().getCtx().getText().trim());
                    } catch (NumberFormatException ignored) {}
                }

                if (toVal != null) {
                    dto.occursMin = fromVal;
                    dto.occursMax = toVal;
                } else if (fromVal != null) {
                    dto.occursMin = fromVal;
                    dto.occursMax = fromVal;
                }

                if (occurs.getOccursDepending() != null && occurs.getOccursDepending().getCtx() != null) {
                    dto.dependingOn = CobolTextCleaner.cleanDependingOn(CobolTextCleaner.cleanContextText(occurs.getOccursDepending().getCtx()));
                }
                if (occurs.getOccursIndexed() != null && occurs.getOccursIndexed().getIndices() != null) {
                    for (var indexCall : occurs.getOccursIndexed().getIndices()) {
                        if (indexCall.getName() != null) dto.indexedBy.add(indexCall.getName());
                    }
                }
            }

            // Children & Level 88 Conditions (propagating effective usage to children)
            if (group.getDataDescriptionEntries() != null) {
                for (DataDescriptionEntry child : group.getDataDescriptionEntries()) {
                    if (child instanceof DataDescriptionEntryExecSql) {
                        recordDataSqlBlock((DataDescriptionEntryExecSql) child, sectionName, dict);
                    } else if (child.getLevelNumber() != null && child.getLevelNumber() == 88) {
                        IrModel.Condition88Dto c88 = mapCondition88(child);
                        if (c88 != null) dto.conditions88.add(c88);
                    } else {
                        IrModel.DataFieldDto childDto = mapDataField(child, dto.usage, sectionName, dict);
                        if (childDto != null) dto.children.add(childDto);
                    }
                }
            }
        } else if (entry instanceof DataDescriptionEntryRename) {
            DataDescriptionEntryRename ren = (DataDescriptionEntryRename) entry;
            dto.level = 66;
            dto.usage = parentUsage != null ? parentUsage : "DISPLAY";
            if (ren.getRenamesClause() != null) {
                if (ren.getRenamesClause().getFrom() != null) {
                    Call fromCall = ren.getRenamesClause().getFrom();
                    dto.renamesFrom = fromCall.getName() != null
                            ? fromCall.getName()
                            : CobolTextCleaner.cleanContextText(fromCall.getCtx());
                }
                if (ren.getRenamesClause().getTo() != null) {
                    Call toCall = ren.getRenamesClause().getTo();
                    dto.renamesThru = toCall.getName() != null
                            ? toCall.getName()
                            : CobolTextCleaner.cleanContextText(toCall.getCtx());
                }
            }
        } else if (entry instanceof DataDescriptionEntryCondition) {
            // Standalone condition
            IrModel.Condition88Dto c88 = mapCondition88(entry);
            if (c88 != null) dto.conditions88.add(c88);
        }

        return dto;
    }

    public static IrModel.Condition88Dto mapCondition88(DataDescriptionEntry entry) {
        IrModel.Condition88Dto c88 = new IrModel.Condition88Dto();
        c88.asgEntry = entry;
        c88.name = entry.getName();
        c88.location = new IrModel.SourceLocationDto(entry.getCtx());

        if (entry instanceof DataDescriptionEntryCondition) {
            DataDescriptionEntryCondition cond = (DataDescriptionEntryCondition) entry;
            if (cond.getValueClause() != null && cond.getValueClause().getValueIntervals() != null) {
                for (ValueInterval interval : cond.getValueClause().getValueIntervals()) {
                    String fromVal = null;
                    String thruVal = null;
                    if (interval.getFromValueStmt() != null && interval.getFromValueStmt().getCtx() != null) {
                        fromVal = CobolTextCleaner.cleanValue(CobolTextCleaner.cleanContextText(interval.getFromValueStmt().getCtx()));
                    } else if (interval.getCtx() != null) {
                        fromVal = CobolTextCleaner.cleanValue(CobolTextCleaner.cleanContextText(interval.getCtx()));
                    }
                    if (interval.getToValueStmt() != null && interval.getToValueStmt().getCtx() != null) {
                        thruVal = CobolTextCleaner.cleanValue(CobolTextCleaner.cleanContextText(interval.getToValueStmt().getCtx()));
                    }
                    if (interval.getCtx() != null) {
                        c88.values.add(CobolTextCleaner.cleanValue(CobolTextCleaner.cleanContextText(interval.getCtx())));
                    } else if (fromVal != null) {
                        c88.values.add(thruVal != null ? (fromVal + " THRU " + thruVal) : fromVal);
                    }
                    if (fromVal != null) {
                        c88.valueIntervals.add(new IrModel.ValueIntervalDto(fromVal, thruVal));
                    }
                }
            } else if (cond.getValueClause() != null && cond.getValueClause().getCtx() != null) {
                String rawVal = CobolTextCleaner.cleanValue(CobolTextCleaner.cleanContextText(cond.getValueClause().getCtx()));
                c88.values.add(rawVal);
                c88.valueIntervals.add(new IrModel.ValueIntervalDto(rawVal, null));
            }
        }
        return c88;
    }

    public static int computeMemoryLayout(
            List<IrModel.DataFieldDto> rootFields,
            String sectionPrefix,
            boolean sequentialRoots,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap) {

        Map<String, IrModel.DataFieldDto> nameMap = new LinkedHashMap<>();
        Map<String, IrModel.DataFieldDto> idToFieldMap = new HashMap<>();

        // Pass 1: Build paths, lengths, deterministic line-based IDs, and symbol index
        for (IrModel.DataFieldDto root : rootFields) {
            buildPathsAndLengths(root, sectionPrefix, null, nameMap, entryToIdMap, nameToIdMap, idToFieldMap);
        }

        // Pass 2: Calculate absolute and relative offsets
        int runningSectionOffset = 0;
        for (IrModel.DataFieldDto root : rootFields) {
            if (isRenamesField(root)) {
                continue;
            }
            int rootBaseOffset = 0;
            if (root.redefines != null) {
                IrModel.DataFieldDto target = resolveRedefinesTarget(root, rootFields, nameMap, entryToIdMap, idToFieldMap);
                if (target != null) {
                    rootBaseOffset = target.byteOffset;
                }
            } else if (sequentialRoots) {
                rootBaseOffset = runningSectionOffset;
            }

            calculateOffsets(root, rootBaseOffset, 0, nameMap, entryToIdMap, idToFieldMap);

            if (sequentialRoots) {
                if (root.redefines == null) {
                    runningSectionOffset += root.byteLength;
                } else {
                    int overlayEnd = rootBaseOffset + root.byteLength;
                    if (overlayEnd > runningSectionOffset) {
                        runningSectionOffset = overlayEnd;
                    }
                }
            }
        }

        // Pass 3: Resolve Level-66 RENAMES spans once all regular offsets and lengths are known
        for (IrModel.DataFieldDto root : rootFields) {
            resolveRenamesRecursive(root, rootFields, nameMap, entryToIdMap, idToFieldMap);
        }
        return runningSectionOffset;
    }

    private static boolean isRenamesField(IrModel.DataFieldDto field) {
        return field != null && (field.level == 66 || field.renamesFrom != null);
    }

    private static void resolveRenamesRecursive(
            IrModel.DataFieldDto field,
            List<IrModel.DataFieldDto> scopeSiblings,
            Map<String, IrModel.DataFieldDto> nameMap,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, IrModel.DataFieldDto> idToFieldMap) {
        if (field == null) return;
        if (isRenamesField(field)) {
            resolveRenamesBounds(field, scopeSiblings, nameMap, entryToIdMap, idToFieldMap);
        }
        if (field.children != null && !field.children.isEmpty()) {
            for (IrModel.DataFieldDto child : field.children) {
                resolveRenamesRecursive(child, field.children, nameMap, entryToIdMap, idToFieldMap);
            }
        }
    }

    private static IrModel.DataFieldDto resolveCallToField(
            Call call,
            String nameHint,
            List<IrModel.DataFieldDto> scopeSiblings,
            Map<String, IrModel.DataFieldDto> nameMap,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, IrModel.DataFieldDto> idToFieldMap) {
        if (call != null) {
            Call unwrapped = call.unwrap() != null ? call.unwrap() : call;
            if (unwrapped instanceof DataDescriptionEntryCall && entryToIdMap != null && idToFieldMap != null) {
                DataDescriptionEntry targetEntry = ((DataDescriptionEntryCall) unwrapped).getDataDescriptionEntry();
                if (targetEntry != null) {
                    String targetId = entryToIdMap.get(targetEntry);
                    if (targetId != null && idToFieldMap.containsKey(targetId)) {
                        return idToFieldMap.get(targetId);
                    }
                }
            }
        }
        if (nameHint != null) {
            String cleanHint = nameHint.trim().toUpperCase();
            if (scopeSiblings != null) {
                for (IrModel.DataFieldDto sib : scopeSiblings) {
                    if (sib.name != null && sib.name.equalsIgnoreCase(cleanHint)) {
                        return sib;
                    }
                    IrModel.DataFieldDto nested = findDescendantByName(sib, cleanHint);
                    if (nested != null) {
                        return nested;
                    }
                }
            }
            if (nameMap != null) {
                return nameMap.get(cleanHint);
            }
        }
        return null;
    }

    private static IrModel.DataFieldDto findDescendantByName(IrModel.DataFieldDto root, String upperName) {
        if (root == null || root.children == null) return null;
        for (IrModel.DataFieldDto child : root.children) {
            if (child.name != null && child.name.equalsIgnoreCase(upperName)) {
                return child;
            }
            IrModel.DataFieldDto deeper = findDescendantByName(child, upperName);
            if (deeper != null) return deeper;
        }
        return null;
    }

    private static void resolveRenamesBounds(
            IrModel.DataFieldDto field,
            List<IrModel.DataFieldDto> scopeSiblings,
            Map<String, IrModel.DataFieldDto> nameMap,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, IrModel.DataFieldDto> idToFieldMap) {
        Call fromCall = null;
        Call toCall = null;
        if (field.asgEntry instanceof DataDescriptionEntryRename) {
            DataDescriptionEntryRename ren = (DataDescriptionEntryRename) field.asgEntry;
            if (ren.getRenamesClause() != null) {
                fromCall = ren.getRenamesClause().getFrom();
                toCall = ren.getRenamesClause().getTo();
            }
        }

        IrModel.DataFieldDto fromTarget = resolveCallToField(fromCall, field.renamesFrom, scopeSiblings, nameMap, entryToIdMap, idToFieldMap);
        IrModel.DataFieldDto thruTarget = field.renamesThru != null
                ? resolveCallToField(toCall, field.renamesThru, scopeSiblings, nameMap, entryToIdMap, idToFieldMap)
                : null;

        if (fromTarget != null) {
            field.renamesFromFieldId = fromTarget.id;
            field.byteOffset = fromTarget.byteOffset;
            field.relativeOffset = fromTarget.relativeOffset;
            if (thruTarget != null) {
                field.renamesThruFieldId = thruTarget.id;
                int spanEnd = thruTarget.byteOffset + thruTarget.byteLength;
                field.byteLength = spanEnd >= fromTarget.byteOffset ? (spanEnd - fromTarget.byteOffset) : fromTarget.byteLength;
            } else {
                field.byteLength = fromTarget.byteLength;
            }
            field.elementByteLength = field.byteLength;
            field.logicalType = "Renames Alias (" + field.byteLength + " bytes)";
        }
    }

    private static IrModel.DataFieldDto resolveRedefinesTarget(
            IrModel.DataFieldDto field,
            List<IrModel.DataFieldDto> searchScope,
            Map<String, IrModel.DataFieldDto> nameMap,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, IrModel.DataFieldDto> idToFieldMap) {

        // 1. Search preceding siblings in current scope first (standard COBOL scope rule)
        if (searchScope != null && field.redefines != null) {
            for (IrModel.DataFieldDto candidate : searchScope) {
                if (candidate == field) break;
                if (field.redefines.equalsIgnoreCase(candidate.name)) {
                    return candidate;
                }
            }
        }

        // 2. Try native ProLeap ASG semantic resolution
        if (field.asgEntry instanceof DataDescriptionEntryGroup) {
            DataDescriptionEntryGroup group = (DataDescriptionEntryGroup) field.asgEntry;
            if (group.getRedefinesClause() != null && group.getRedefinesClause().getRedefinesCall() != null) {
                Call call = group.getRedefinesClause().getRedefinesCall();
                if (call instanceof DataDescriptionEntryCall) {
                    DataDescriptionEntry targetEntry = ((DataDescriptionEntryCall) call).getDataDescriptionEntry();
                    if (targetEntry != null && entryToIdMap != null && idToFieldMap != null) {
                        String targetId = entryToIdMap.get(targetEntry);
                        if (targetId != null && idToFieldMap.containsKey(targetId)) {
                            return idToFieldMap.get(targetId);
                        }
                    }
                }
            }
        }

        // 3. Fallback to qualified or flat nameMap
        if (nameMap != null && field.redefines != null) {
            String qTarget = (field.qualifiedName != null && field.qualifiedName.contains(".")
                    ? field.qualifiedName.substring(0, field.qualifiedName.lastIndexOf('.')) + "." + field.redefines
                    : field.redefines);
            IrModel.DataFieldDto target = nameMap.get(qTarget.toUpperCase());
            if (target != null) return target;
            return nameMap.get(field.redefines.toUpperCase());
        }

        return null;
    }

    private static void buildPathsAndLengths(
            IrModel.DataFieldDto field,
            String sectionPrefix,
            String parentPath,
            Map<String, IrModel.DataFieldDto> nameMap,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, String> nameToIdMap,
            Map<String, IrModel.DataFieldDto> idToFieldMap) {

        String path = parentPath == null ? field.name : parentPath + "." + field.name;
        field.qualifiedName = path;

        int line = field.location != null ? field.location.startLine : 0;
        String cleanName = field.name.replaceAll("[^a-zA-Z0-9_-]", "_");
        String baseId = sectionPrefix + "_L" + line + "_" + cleanName;
        if (idToFieldMap != null && idToFieldMap.containsKey(baseId)) {
            int occurrence = 2;
            while (idToFieldMap.containsKey(baseId + "_" + occurrence)) {
                occurrence++;
            }
            field.id = baseId + "_" + occurrence;
        } else {
            field.id = baseId;
        }

        io.proleap.cobol.preprocessor.CobolSourceMap sourceMap = io.proleap.cobol.preprocessor.CobolSourceMapContext.get();
        String primaryFile = sourceMap != null ? sourceMap.getPrimarySourceFile() : "";
        if (field.location != null && field.location.sourceFile != null && !field.location.sourceFile.isEmpty()) {
            String locName = new java.io.File(field.location.sourceFile).getName();
            String primaryName = (primaryFile != null && !primaryFile.isEmpty()) ? new java.io.File(primaryFile).getName() : "";
            if (primaryName.isEmpty() || !locName.equalsIgnoreCase(primaryName)) {
                String copyStem = locName.replaceFirst("\\.[^.]+$", "").toUpperCase();
                field.copybookFieldId = copyStem + ":L" + line;
            }
        }

        if (field.asgEntry != null && entryToIdMap != null) {
            entryToIdMap.put(field.asgEntry, field.id);
        }
        if (idToFieldMap != null) {
            idToFieldMap.put(field.id, field);
        }
        if (nameToIdMap != null && !Boolean.TRUE.equals(field.isFiller)) {
            nameToIdMap.putIfAbsent(field.name.toUpperCase(), field.id);
            nameToIdMap.put(path.toUpperCase(), field.id);
        }

        for (IrModel.Condition88Dto c88 : field.conditions88) {
            c88.parentFieldId = field.id;
            String cleanC88 = (c88.name != null ? c88.name : "COND").replaceAll("[^a-zA-Z0-9_-]", "_");
            c88.id = field.id + "_88_" + cleanC88;
            if (c88.asgEntry != null && entryToIdMap != null) {
                entryToIdMap.put(c88.asgEntry, field.id);
            }
            if (nameToIdMap != null && c88.name != null && !c88.name.trim().isEmpty()) {
                nameToIdMap.putIfAbsent(c88.name.toUpperCase(), field.id);
                nameToIdMap.put((path + "." + c88.name).toUpperCase(), field.id);
            }
        }

        nameMap.putIfAbsent(field.name.toUpperCase(), field);
        nameMap.put(path.toUpperCase(), field);

        if (isRenamesField(field)) {
            field.elementByteLength = 0;
            field.byteLength = 0;
            field.logicalType = "Renames Alias";
            return;
        }

        populatePicGeometry(field);

        int multiplier = (field.occursMax != null && field.occursMax > 0) ? field.occursMax : 1;

        if (field.children.isEmpty()) {
            int elemBytes = calculateElementaryByteLength(field.pic, field.usage);
            field.elementByteLength = elemBytes;
            field.byteLength = elemBytes * multiplier;
            field.logicalType = inferLogicalType(field);
        } else {
            int totalGroupBytes = 0;
            for (IrModel.DataFieldDto child : field.children) {
                buildPathsAndLengths(child, sectionPrefix, path, nameMap, entryToIdMap, nameToIdMap, idToFieldMap);
                if (child.redefines == null && !isRenamesField(child)) {
                    totalGroupBytes += child.byteLength;
                }
            }
            field.elementByteLength = totalGroupBytes;
            field.byteLength = totalGroupBytes * multiplier;
            field.logicalType = inferLogicalType(field);
        }
    }

    private static void populatePicGeometry(IrModel.DataFieldDto field) {
        if (field.pic == null || field.pic.trim().isEmpty()) {
            return;
        }
        String pic = field.pic.toUpperCase().trim();
        if (pic.contains("X") || pic.contains("A")) {
            return;
        }
        int intDigits;
        int decDigits;
        if (pic.contains("V") || pic.contains(".")) {
            String[] parts = pic.contains("V") ? pic.split("V", 2) : pic.split("\\.", 2);
            intDigits = countDigits(expandPicRepetitions(parts[0]));
            decDigits = parts.length > 1 ? countDigits(expandPicRepetitions(parts[1])) : 0;
        } else {
            intDigits = countDigits(expandPicRepetitions(pic));
            decDigits = 0;
        }
        if (intDigits + decDigits > 0) {
            field.integerDigits = intDigits;
            field.scaleDigits = decDigits;
            field.isSigned = pic.contains("S") || pic.contains("+") || pic.contains("-") || pic.contains("CR") || pic.contains("DB");
        }
    }

    private static void calculateOffsets(
            IrModel.DataFieldDto field,
            int absoluteOffset,
            int relativeOffset,
            Map<String, IrModel.DataFieldDto> nameMap,
            Map<DataDescriptionEntry, String> entryToIdMap,
            Map<String, IrModel.DataFieldDto> idToFieldMap) {

        field.byteOffset = absoluteOffset;
        field.relativeOffset = relativeOffset;

        int childRunningRelOffset = 0;
        for (IrModel.DataFieldDto child : field.children) {
            if (isRenamesField(child)) {
                continue;
            }
            if (child.redefines != null) {
                IrModel.DataFieldDto target = resolveRedefinesTarget(child, field.children, nameMap, entryToIdMap, idToFieldMap);
                if (target != null) {
                    calculateOffsets(child, target.byteOffset, target.relativeOffset, nameMap, entryToIdMap, idToFieldMap);
                    continue;
                }
            }

            int childAbs = absoluteOffset + childRunningRelOffset;
            int childRel = childRunningRelOffset;
            calculateOffsets(child, childAbs, childRel, nameMap, entryToIdMap, idToFieldMap);
            childRunningRelOffset += child.byteLength;
        }
    }

    public static String inferLogicalType(IrModel.DataFieldDto field) {
        if (!field.children.isEmpty()) {
            if (field.occursMax != null && field.occursMax > 1) {
                return "Group Array [" + field.occursMax + "]";
            }
            return "Group";
        }

        String pic = field.pic != null ? field.pic.toUpperCase().trim() : "";
        String usage = (field.usage != null ? field.usage : "DISPLAY").toUpperCase().replace("-", "_");

        if (pic.isEmpty()) {
            if ("POINTER".equals(usage) || "PROCEDURE_POINTER".equals(usage)) {
                return "Memory Pointer (4 bytes)";
            }
            if ("INDEX".equals(usage)) {
                return "Table Index (4 bytes)";
            }
            if ("COMP_1".equals(usage)) {
                return "Float (Single Precision, 4 bytes)";
            }
            if ("COMP_2".equals(usage)) {
                return "Double (Double Precision, 8 bytes)";
            }
            return field.children.isEmpty() ? "Elementary" : "Group";
        }

        boolean isSigned = pic.contains("S");
        boolean hasDecimal = pic.contains("V") || pic.contains(".");

        int totalDigits;
        int decDigits;
        if (hasDecimal) {
            String[] parts = pic.contains("V") ? pic.split("V", 2) : pic.split("\\.", 2);
            String intPart = expandPicRepetitions(parts[0]);
            String decPart = parts.length > 1 ? expandPicRepetitions(parts[1]) : "";
            int intDigits = countDigits(intPart);
            decDigits = countDigits(decPart);
            totalDigits = intDigits + decDigits;
        } else {
            String expanded = expandPicRepetitions(pic);
            totalDigits = countDigits(expanded);
            decDigits = 0;
        }

        if (pic.contains("X") || pic.contains("A")) {
            String expanded = expandPicRepetitions(pic);
            int length = expanded.length();
            return "Alphanumeric (" + length + " chars)";
        }

        if ("COMP_3".equals(usage) || "PACKED_DECIMAL".equals(usage)) {
            String signStr = isSigned ? "Signed " : "";
            if (hasDecimal) {
                return signStr + "Decimal(" + totalDigits + ", " + decDigits + ") Packed";
            }
            return signStr + "Integer(" + totalDigits + ") Packed";
        }

        if ("COMP".equals(usage) || "COMP_4".equals(usage) || "COMP_5".equals(usage) || "BINARY".equals(usage)) {
            String signStr = isSigned ? "Signed " : "Unsigned ";
            if (totalDigits <= 4) {
                return signStr + "SmallInt (16-bit Binary)";
            } else if (totalDigits <= 9) {
                return signStr + "Integer (32-bit Binary)";
            } else {
                return signStr + "BigInt (64-bit Binary)";
            }
        }

        if ("COMP_1".equals(usage)) {
            return "Float (Single Precision, 4 bytes)";
        }
        if ("COMP_2".equals(usage)) {
            return "Double (Double Precision, 8 bytes)";
        }

        String signStr = isSigned ? "Signed " : "";
        if (hasDecimal) {
            return signStr + "Decimal Display (" + totalDigits + ", " + decDigits + ")";
        }
        return signStr + "Numeric Display (" + totalDigits + " digits)";
    }

    public static int calculateElementaryByteLength(String pic, String usage) {
        String u = usage != null ? usage.toUpperCase().replace("-", "_") : "DISPLAY";

        if (pic == null || pic.trim().isEmpty()) {
            if ("POINTER".equals(u) || "INDEX".equals(u) || "PROCEDURE_POINTER".equals(u)) return 4;
            if ("COMP_1".equals(u)) return 4;
            if ("COMP_2".equals(u)) return 8;
            return 0;
        }

        String normalizedPic = expandPicRepetitions(pic.toUpperCase().trim());
        int totalDigits = countDigits(normalizedPic);
        int displayChars = countDisplayCharacters(normalizedPic);

        switch (u) {
            case "COMP":
            case "COMP_4":
            case "COMP_5":
            case "BINARY":
                if (totalDigits <= 4) return 2;
                if (totalDigits <= 9) return 4;
                return 8;

            case "COMP_3":
            case "PACKED_DECIMAL":
                return (totalDigits / 2) + 1;

            case "COMP_1":
                return 4;

            case "COMP_2":
                return 8;

            case "POINTER":
            case "INDEX":
            case "PROCEDURE_POINTER":
                return 4;

            case "DISPLAY":
            default:
                return displayChars > 0 ? displayChars : (totalDigits > 0 ? totalDigits : 1);
        }
    }

    public static String expandPicRepetitions(String pic) {
        if (pic == null) return "";
        StringBuilder sb = new StringBuilder();
        int i = 0;
        while (i < pic.length()) {
            char c = pic.charAt(i);
            if (c == '(') {
                int close = pic.indexOf(')', i);
                if (close != -1 && sb.length() > 0) {
                    String numStr = pic.substring(i + 1, close).trim();
                    char prevChar = sb.charAt(sb.length() - 1);
                    try {
                        int count = Integer.parseInt(numStr);
                        for (int k = 1; k < count; k++) {
                            sb.append(prevChar);
                        }
                    } catch (NumberFormatException ignored) {}
                    i = close + 1;
                    continue;
                }
            }
            sb.append(c);
            i++;
        }
        return sb.toString();
    }

    public static int countDigits(String normalizedPic) {
        int digits = 0;
        for (int i = 0; i < normalizedPic.length(); i++) {
            char c = normalizedPic.charAt(i);
            if (c == '9' || c == 'Z' || c == '*' || c == '+' || c == '-' || c == '$') {
                digits++;
            }
        }
        return digits;
    }

    public static int countDisplayCharacters(String normalizedPic) {
        int chars = 0;
        for (int i = 0; i < normalizedPic.length(); i++) {
            char c = normalizedPic.charAt(i);
            if (c == 'V' || c == 'S') {
                continue; // Virtual decimal or non-separate sign consumes 0 display bytes
            }
            if (c == 'C' && i + 1 < normalizedPic.length() && normalizedPic.charAt(i + 1) == 'R') {
                chars += 2;
                i++;
                continue;
            }
            if (c == 'D' && i + 1 < normalizedPic.length() && normalizedPic.charAt(i + 1) == 'B') {
                chars += 2;
                i++;
                continue;
            }
            chars++;
        }
        return chars;
    }
}
