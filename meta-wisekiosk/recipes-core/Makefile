# Unit tests of the C files the kiosk recipes compile. Each test includes its recipe's source file whole and replaces
# the OS and library calls with mocks, so the code under test is the code the image ships. The build reads CFLAGS and
# LDFLAGS from the environment, where the shared C check sets the coverage, sanitizer and warning flags, and writes the
# compilation database cppcheck reads.
#   make -C meta-wisekiosk/recipes-core check

# g++ as a C compiler: the shared C check puts only g++ of its pinned toolchain on the PATH, and reads the coverage
# counts with that toolchain's gcov, which cannot read the counts of another compiler's version, such as the cc of
# the host.
ifeq ($(origin CC),default)
CC := g++ -x c
endif

build := $(abspath ../../build/c-tests)
sources := kiosk-bootprof/kiosk-bootprof kiosk-drmgrab/kiosk-drmgrab kiosk-session/kiosk-browser

includes_kiosk-bootprof/kiosk-bootprof :=
includes_kiosk-drmgrab/kiosk-drmgrab := -Ikiosk-drmgrab/mocks
includes_kiosk-session/kiosk-browser := -Ikiosk-session/mocks

define compile
$$(build)/$(notdir $(1))_test: $(1)_test.c $(dir $(1))files/$(notdir $(1)).c $$(wildcard $(dir $(1))mocks/*.h $(dir $(1))mocks/*/*.h)
	mkdir -p $$(build)
	$$(CC) $$(CFLAGS) $$(includes_$(1)) -o $$@ $$< $$(LDFLAGS)
endef

define entry
{"directory": "$(CURDIR)", "file": "$(CURDIR)/$(1)_test.c", "command": "$(CC) $(CFLAGS) $(includes_$(1)) -o $(build)/$(notdir $(1))_test $(1)_test.c $(LDFLAGS)"}
endef

binaries := $(foreach source,$(sources),$(build)/$(notdir $(source))_test)

.PHONY: check
check: $(build)/compile_commands.json $(binaries)
	set -e; for binary in $(binaries); do $$binary; done

$(foreach source,$(sources),$(eval $(call compile,$(source))))

$(build)/compile_commands.json: Makefile
	mkdir -p $(build)
	printf '[\n' > $@
	$(foreach source,$(filter-out $(lastword $(sources)),$(sources)),printf '%s,\n' '$(call entry,$(source))' >> $@;)
	printf '%s\n]\n' '$(call entry,$(lastword $(sources)))' >> $@
