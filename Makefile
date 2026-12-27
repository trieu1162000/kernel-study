# SPDX-License-Identifier: GPL-2.0-only
#
# Static checks for kernel-study documentation and artifacts.

.PHONY: all check check-public check-links install-hooks

all: check

check: check-links check-public
	@python3 -m py_compile tests/check-links.py tests/check-public.py tests/check-commit-msg.py
	@python3 tests/test-check-public.py
	@echo "static checks passed"

check-public:
	@python3 tests/check-public.py

check-links:
	@python3 tests/check-links.py

install-hooks:
	git config core.hooksPath .githooks
	chmod +x .githooks/commit-msg
	@echo "installed .githooks/commit-msg"
