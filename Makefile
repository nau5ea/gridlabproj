PYTHON ?= python3

.PHONY: all profiles profiles-placeholder run analyze plots verify diagram report clean

all: profiles run analyze plots verify

profiles:
	$(PYTHON) scripts/prepare_real_profiles.py

profiles-placeholder:
	$(PYTHON) scripts/generate_profiles.py --force

run:
	$(PYTHON) scripts/run_cases.py --all-candidates

analyze:
	$(PYTHON) scripts/analyze.py

plots:
	$(PYTHON) scripts/plot_results.py

verify:
	$(PYTHON) scripts/verify_results.py

diagram:
	dot -Tpng docs/one_line_diagram.dot -o docs/one_line_diagram.png
	dot -Tsvg docs/one_line_diagram.dot -o docs/one_line_diagram.svg
	pdflatex -interaction=nonstopmode -output-directory=docs docs/one_line_diagram_tikz.tex
	pdftoppm -png -r 300 -singlefile docs/one_line_diagram_tikz.pdf docs/one_line_diagram_tikz

report: plots
	pdflatex -interaction=nonstopmode -output-directory=report report/report.tex
	pdflatex -interaction=nonstopmode -output-directory=report report/report.tex

clean:
	rm -f outputs/*.csv outputs/logs/*.log gridlabd.xml
	rm -rf outputs/analysis
	rm -f figures/*.png
	rm -rf glm/cases/generated
	rm -f docs/*.aux docs/*.log docs/*.out
	rm -f report/*.aux report/*.log report/*.out
