# ProLeap Rust grammar probe

This probe evaluates the syntax front end described in the [migration blueprint](../../docs/rust-parser-blueprint.md). It uses Java to prepare two inputs per fixture. The first is the normalized source before copybook expansion. The second is the expanded source fed to the main grammar. The Rust executable parses both stages with its `PATH` empty and prints their syntax trees. Copybook expansion, physical source maps, and canonical IR still need native implementations.

## Reproduce on Windows

Use the [native build instructions](../../rust-parser/README.md#build) to extract the two pinned grammar files under `build/proleap-grammars/` first. The probe also requires the bundled ProLeap JAR, a JDK, Cargo, and Python. Run from the repository root. The copied probe and generated files live under the ignored `build/` directory.

```powershell
$probe = 'build/migrate-to-rust/reproduce-grammar-probe'
New-Item -ItemType Directory -Force "$probe/src", "$probe/java" | Out-Null
Copy-Item tests/grammar_probe/Cargo.toml, tests/grammar_probe/Cargo.lock -Destination $probe
Copy-Item tests/grammar_probe/evaluate.py, tests/grammar_probe/DumpOracleInputs.java -Destination $probe
Copy-Item tests/grammar_probe/src/main.rs "$probe/src/main.rs"
$grammar = 'build/proleap-grammars/src/main/antlr4/io/proleap/cobol'
$generator = "$probe/antlr4-4.13.3-SNAPSHOT-complete.jar"
Invoke-WebRequest 'https://github.com/antlr4rust/antlr4/releases/download/v0.6.0/antlr4-4.13.3-SNAPSHOT-complete.jar' -OutFile $generator
if ((Get-FileHash $generator).Hash -ne '391E77311794F7C8FED2BC6D291F54B04725E37456D79E1981EDFD3FC919B677') {
    throw 'Unexpected generator SHA-256'
}
java -jar $generator -Dlanguage=Rust -Xexact-output-dir -o "$probe/src" "$grammar/Cobol.g4" "$grammar/CobolPreprocessor.g4"
if ($LASTEXITCODE) { throw 'Rust grammar generation failed' }
cargo build --locked --manifest-path "$probe/Cargo.toml"
if ($LASTEXITCODE) { throw 'Rust grammar probe build failed' }

$jar = 'cobolscope/lib/proleap-cobol-parser.jar'
$javaSources = (Get-ChildItem java -Recurse -Filter '*.java').FullName
javac --release 17 -cp $jar -d "$probe/java" $javaSources
if ($LASTEXITCODE) { throw 'Oracle Java compilation failed' }
$fixtures = 'tests/fixtures'
$bank = "$fixtures/bank_of_z"
$sources = @(
    "$fixtures/TEST-DATA-DICT.cbl"
    "$fixtures/TEST-COMPLEX-LAYOUT.cbl"
    "$fixtures/TEST-GRAPH-EDGE-CASES.cbl"
    "$bank/cobol/DELACC.cbl"
    "$bank/cobol/GETCOMPY.cbl"
    "$bank/cobol/XFRFUN.cbl"
    'tests/grammar_probe/fixtures/BASIC.cbl'
    'tests/grammar_probe/fixtures/COPYDEMO.cbl'
    'tests/grammar_probe/fixtures/HELLO.cbl'
)
$sources | ForEach-Object { (Resolve-Path $_).Path } | Set-Content -Encoding utf8NoBOM "$probe/manifest.txt"
java -cp "$probe/java;$jar" "$probe/DumpOracleInputs.java" "$probe/manifest.txt" "$probe/oracle-inputs" "$bank/copy" tests/grammar_probe/fixtures
if ($LASTEXITCODE) { throw 'Oracle input preparation failed' }
python "$probe/evaluate.py" "$probe/target/debug/cobol-grammar-probe.exe"
```

On Linux, use the same generated sources, Cargo lockfile, and prepared inputs. Run `cargo build --locked` in the probe directory and `python3 evaluate.py target/debug/cobol-grammar-probe`. The probe checks for diagnostics on malformed input and requires both a successful exit and empty stderr for valid fixtures. Inspect the saved `.tree` files for the syntax nodes required by the first native slice.
