# Unit tests of the C files the kiosk recipes compile. Each test includes its recipe's source file whole, so the code
# under test is the code the image ships, with the OS and library calls redirected by macros to mocks defined in a
# separate unit (<recipe>/mocks/<unit>_mock.c), where no redirection reaches. Each case runs in a child process, and
# the case runner (testing/case.c) judges how it ended (returned, or exited with the status the case states), that no
# check failed, and what it wrote to stdout and stderr. The runner is built here rather than adopted: cmocka and Unity
# catch failures with longjmp in one process, so the code's own exit ends the run; Check's exit tests judge the status
# alone, which cannot tell a sanitizer's report from the code's own exit 1; Criterion would add a fetched library to
# the measured run. The build reads CFLAGS and LDFLAGS from the environment, where the shared C check sets the
# coverage, sanitizer and warning flags, and writes the compilation database cppcheck reads, one entry per source.
#   make -C meta-wisekiosk/recipes-core check

# g++ as a C compiler: the shared C check puts only g++ of its pinned toolchain on the PATH, and reads the coverage
# counts with that toolchain's gcov, which cannot read the counts of another compiler's version, such as the cc of
# the host. Each source compiles alone with -c, since g++ given two sources compiles the second as C++, and the link
# names -x none, since -x c would read the objects as C source.
ifeq ($(origin CC),default)
CC := g++ -x c
endif

# The board's dialect: poky's GCC 13 compiles the recipes at its default, which they do not state.
std := -std=gnu17

build := $(abspath ../../build/c-tests)
units := kiosk-bootprof/kiosk-bootprof kiosk-drmgrab/kiosk-drmgrab kiosk-session/kiosk-browser

includes_kiosk-bootprof/kiosk-bootprof := -Itesting -Ikiosk-bootprof/mocks
includes_kiosk-drmgrab/kiosk-drmgrab := -Itesting -Ikiosk-drmgrab/mocks
includes_kiosk-session/kiosk-browser := -Itesting -Ikiosk-session/mocks

mock_headers = $(wildcard $(dir $(1))mocks/*.h $(dir $(1))mocks/*/*.h)

define unit
$$(build)/$(notdir $(1))_test.o: $(1)_test.c $(dir $(1))files/$(notdir $(1)).c $$(call mock_headers,$(1)) testing/case.h
	mkdir -p $$(build)
	$$(CC) $$(CFLAGS) $$(std) $$(includes_$(1)) -c -o $$@ $$<

$$(build)/$(notdir $(1))_mock.o: $(dir $(1))mocks/$(notdir $(1))_mock.c $$(call mock_headers,$(1)) testing/case.h
	mkdir -p $$(build)
	$$(CC) $$(CFLAGS) $$(std) $$(includes_$(1)) -c -o $$@ $$<

$$(build)/$(notdir $(1))_test: $$(build)/$(notdir $(1))_test.o $$(build)/$(notdir $(1))_mock.o $$(build)/case.o
	$$(CC) $$(CFLAGS) -x none -o $$@ $$^ $$(LDFLAGS)
endef

# One compilation database entry: the source, its include flags and its object.
define entry
{"directory": "$(CURDIR)", "file": "$(CURDIR)/$(1)", "command": "$(CC) $(CFLAGS) $(std) $(2) -c -o $(build)/$(3) $(1)"}
endef

comma := ,
entries := $(call entry,testing/case.c,,case.o)$(foreach u,$(units),$(comma) \
	$(call entry,$(u)_test.c,$(includes_$(u)),$(notdir $(u))_test.o)$(comma) \
	$(call entry,$(dir $(u))mocks/$(notdir $(u))_mock.c,$(includes_$(u)),$(notdir $(u))_mock.o))

binaries := $(foreach u,$(units),$(build)/$(notdir $(u))_test)

.PHONY: check
check: $(build)/compile_commands.json $(binaries)
	set -e; for binary in $(binaries); do $$binary; done

$(build)/case.o: testing/case.c testing/case.h
	mkdir -p $(build)
	$(CC) $(CFLAGS) $(std) -c -o $@ $<

$(foreach u,$(units),$(eval $(call unit,$(u))))

$(build)/compile_commands.json: Makefile
	mkdir -p $(build)
	printf '[\n%s\n]\n' '$(entries)' > $@
