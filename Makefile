PREFIX ?= /usr/local
BINDIR ?= $(PREFIX)/bin
DATADIR ?= $(PREFIX)/share

.PHONY: all install uninstall

all:
	@echo "Run 'make install' (as root, or via su / doas / sudo) to install xwinwrap-gui."

install:
	mkdir -p "$(DESTDIR)$(BINDIR)"
	mkdir -p "$(DESTDIR)$(DATADIR)/applications"
	install -m 755 xwinwrap-gui.py "$(DESTDIR)$(BINDIR)/xwinwrap-gui"
	install -m 644 xwinwrap-gui.desktop "$(DESTDIR)$(DATADIR)/applications/xwinwrap-gui.desktop"

uninstall:
	rm -f "$(DESTDIR)$(BINDIR)/xwinwrap-gui"
	rm -f "$(DESTDIR)$(DATADIR)/applications/xwinwrap-gui.desktop"
