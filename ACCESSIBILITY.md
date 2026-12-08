# Accessibility

caldav-sync runs as a background service in Docker. It has no graphical user
interface of its own. You set it up by editing two YAML files and running
Docker commands in a terminal.

## Our commitment

We want the setup documentation and the command-line output to work for
everyone, including people who use screen readers or text-only terminals. If
something is hard to follow or read, please tell us.

## Supported environments

- Documentation: the README and these project files, in any browser or text
  viewer.
- Terminal: any terminal that runs Docker Compose. Output is plain text with
  no colour required to understand it.
- Monitoring: notifications go to a URL you choose (for example, a health
  checking service), so they work with whatever alerts you already use.

## Known limitations

- The setup relies on editing YAML files and running terminal commands. There
  is no web interface and no guided setup.
- Error messages are written for a terminal user. They name the problem and
  the fix, but they are not translated.

## Reporting a barrier

Open an issue using the bug report template and describe the barrier and the
environment you were using. If you prefer, email security@awdevops.com with the
subject line "Accessibility".
