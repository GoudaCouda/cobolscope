import io.proleap.cobol.asg.params.impl.CobolParserParamsImpl;
import io.proleap.cobol.preprocessor.CobolPreprocessor.CobolSourceFormatEnum;
import io.proleap.cobol.preprocessor.impl.CobolPreprocessorImpl;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

class DumpOracleInputs extends CobolPreprocessorImpl {
    public static void main(String[] args) throws Exception {
        var oracle = new DumpOracleInputs();
        var params = new CobolParserParamsImpl();
        params.setFormat(CobolSourceFormatEnum.FIXED);
        params.setCopyBookDirectories(List.of(Path.of(args[2]).toFile(), Path.of(args[3]).toFile()));
        params.setCopyBookExtensions(List.of("cpy", "cbl", "cob", "copy", "inc", "txt", ""));
        var sources = Files.readAllLines(Path.of(args[0]));
        var dest = Path.of(args[1]);
        Files.createDirectories(dest);
        for (var file : sources) {
            var path = Path.of(file);
            var lines = oracle.rewriteLines(oracle.readLines(Files.readString(path, params.getCharset()), params));
            Files.writeString(dest.resolve(path.getFileName() + ".before-copy"), oracle.createLineWriter().serialize(lines));
            Files.writeString(dest.resolve(path.getFileName() + ".after-copy"), oracle.process(path.toFile(), params));
        }
    }
}
