# every test in this package runs behind the kill guard (stage/testguard.py): no signal to pid <= 1 or our own group
from stage import testguard

testguard.install()
