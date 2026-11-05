/*
 * Copyright (C) 2017, Ulrich Wolffgang <ulrich.wolffgang@proleap.io>
 * Modifications Copyright (c) 2026 CobolScope Contributors.
 * All rights reserved.
 *
 * This software may be modified and distributed under the terms
 * of the MIT license. See the LICENSE file for details.
 */

package io.proleap.cobol.preprocessor.sub.document.impl;

import org.antlr.v4.runtime.CharStreams;
import org.antlr.v4.runtime.CommonTokenStream;
import org.antlr.v4.runtime.tree.ParseTreeWalker;

import org.antlr.v4.runtime.BailErrorStrategy;
import org.antlr.v4.runtime.DefaultErrorStrategy;
import org.antlr.v4.runtime.RecognitionException;
import org.antlr.v4.runtime.atn.PredictionMode;
import org.antlr.v4.runtime.misc.ParseCancellationException;

import io.proleap.cobol.CobolPreprocessorLexer;
import io.proleap.cobol.CobolPreprocessorParser;
import io.proleap.cobol.CobolPreprocessorParser.StartRuleContext;
import io.proleap.cobol.asg.params.CobolParserParams;
import io.proleap.cobol.asg.runner.ThrowingErrorListener;
import io.proleap.cobol.preprocessor.CobolPreprocessorResult;
import io.proleap.cobol.preprocessor.CobolSourceMap;
import io.proleap.cobol.preprocessor.sub.document.CobolDocumentParser;
import io.proleap.cobol.preprocessor.sub.document.CobolDocumentParserListener;

/**
 * Preprocessor, which parses and processes COPY REPLACE and EXEC SQL
 * statements and constructs physical source mapping.
 */
public class CobolDocumentParserImpl implements CobolDocumentParser {

	protected final String[] triggers = new String[] { "cbl", "copy", "exec sql", "exec sqlims", "exec cics", "process",
			"replace", "eject", "skip1", "skip2", "skip3", "title" };

	protected boolean containsTrigger(final String code, final String[] triggers) {
		final String codeLowerCase = code.toLowerCase();
		boolean result = false;

		for (final String trigger : triggers) {
			final boolean containsTrigger = codeLowerCase.contains(trigger);

			if (containsTrigger) {
				result = true;
				break;
			}
		}

		return result;
	}

	protected CobolDocumentParserListener createDocumentParserListener(final CobolParserParams params,
			final CommonTokenStream tokens) {
		return new CobolDocumentParserListenerImpl(params, tokens);
	}

	protected CobolDocumentParserListener createDocumentParserListener(final CobolParserParams params,
			final CommonTokenStream tokens, final String sourceFileName, final CobolSourceMap sourceMap) {
		return new CobolDocumentParserListenerImpl(params, tokens, sourceFileName, sourceMap);
	}

	protected CobolDocumentParserListener createDocumentParserListener(final CobolParserParams params,
			final CommonTokenStream tokens, final String sourceFileName, final CobolSourceMap sourceMap, final int[] lineMap) {
		return new CobolDocumentParserListenerImpl(params, tokens, sourceFileName, sourceMap, lineMap);
	}

	@Override
	public String processLines(final String code, final CobolParserParams params) {
		return processLinesWithSourceMap(code, params, "", new CobolSourceMap("")).code;
	}

	public CobolPreprocessorResult processLinesWithSourceMap(final String code, final CobolParserParams params,
			final String sourceFileName, final CobolSourceMap sourceMap) {
		return processLinesWithSourceMap(code, params, sourceFileName, sourceMap, null);
	}

	public CobolPreprocessorResult processLinesWithSourceMap(final String code, final CobolParserParams params,
			final String sourceFileName, final CobolSourceMap sourceMap, final int[] lineMap) {
		final boolean requiresProcessorExecution = containsTrigger(code, triggers);
		final String result;

		if (requiresProcessorExecution) {
			result = processWithParser(code, params, sourceFileName, sourceMap, lineMap);
		} else {
			result = code;
			int lines = 1;
			for (int i = 0; i < code.length(); i++) {
				if (code.charAt(i) == '\n') lines++;
			}
			CobolDocumentParserListenerImpl.addCodeSegments(sourceMap, 1, lines, 1, lines, sourceFileName, lineMap);
		}

		return new CobolPreprocessorResult(result, sourceMap);
	}

	protected String processWithParser(final String code, final CobolParserParams params) {
		return processWithParser(code, params, "", new CobolSourceMap(""), null);
	}

	protected String processWithParser(final String code, final CobolParserParams params,
			final String sourceFileName, final CobolSourceMap sourceMap) {
		return processWithParser(code, params, sourceFileName, sourceMap, null);
	}

	protected String processWithParser(final String code, final CobolParserParams params,
			final String sourceFileName, final CobolSourceMap sourceMap, final int[] lineMap) {
		// run the lexer
		final CobolPreprocessorLexer lexer = new CobolPreprocessorLexer(CharStreams.fromString(code));

		if (!params.getIgnoreSyntaxErrors()) {
			// register an error listener, so that preprocessing stops on errors
			lexer.removeErrorListeners();
			lexer.addErrorListener(new ThrowingErrorListener());
		}

		// get a list of matched tokens
		final CommonTokenStream tokens = new CommonTokenStream(lexer);

		// pass the tokens to the parser
		final CobolPreprocessorParser parser = new CobolPreprocessorParser(tokens);

		// Two-Stage SLL -> LL prediction fast-path
		StartRuleContext startRule = null;
		try {
			parser.getInterpreter().setPredictionMode(PredictionMode.SLL);
			parser.removeErrorListeners();
			parser.setErrorHandler(new BailErrorStrategy());

			startRule = parser.startRule();
		} catch (final ParseCancellationException | RecognitionException ex) {
			// Fast path failed on ambiguous or invalid rule: rewind and fall back to full LL
			tokens.seek(0);
			parser.reset();
			parser.getInterpreter().setPredictionMode(PredictionMode.LL);

			if (!params.getIgnoreSyntaxErrors()) {
				parser.removeErrorListeners();
				parser.addErrorListener(new ThrowingErrorListener());
			} else {
				parser.setErrorHandler(new DefaultErrorStrategy());
			}

			startRule = parser.startRule();
		} catch (final Exception ex) {
			tokens.seek(0);
			parser.reset();
			parser.getInterpreter().setPredictionMode(PredictionMode.LL);

			if (!params.getIgnoreSyntaxErrors()) {
				parser.removeErrorListeners();
				parser.addErrorListener(new ThrowingErrorListener());
			} else {
				parser.setErrorHandler(new DefaultErrorStrategy());
			}

			startRule = parser.startRule();
		}

		// analyze contained copy books
		final CobolDocumentParserListener listener = createDocumentParserListener(params, tokens, sourceFileName, sourceMap, lineMap);
		final ParseTreeWalker walker = new ParseTreeWalker();

		walker.walk(listener, startRule);

		final String result = listener.context().read();
		return result;
	}
}
