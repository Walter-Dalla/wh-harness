"""Tests for shell_words.py: the simple commands of a Bash command string.

    python3 -m unittest tests.test_shell_words
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'plugins', 'wh', 'scripts'))
from shell_words import commands  # noqa: E402


class ShellWordsTest(unittest.TestCase):
    def test_operators_end_a_command(self):
        self.assertEqual(commands('a && b; c | d'), [['a'], ['b'], ['c'], ['d']])
        self.assertEqual(commands('(a || b) & c;'), [['a'], ['b'], ['c']])

    def test_a_quoted_string_is_one_word(self):
        cmds = commands('git -C "/x y" commit -m "fix (agent_cost.py); done"')
        self.assertEqual(len(cmds), 1)
        self.assertEqual(cmds[0], ['git', '-C', '/x y', 'commit', '-m', 'fix (agent_cost.py); done'])
        self.assertEqual(commands('echo ";" x'), [['echo', ';', 'x']])
        self.assertEqual(commands("grep -nE 'wave_prep.sh|merge_lane.sh|x' f"),
                         [['grep', '-nE', 'wave_prep.sh|merge_lane.sh|x', 'f']])

    def test_newlines_end_a_command_outside_quotes_only(self):
        self.assertEqual(commands('echo first\n/p/scripts/x.sh /r'), [['echo', 'first'], ['/p/scripts/x.sh', '/r']])
        self.assertEqual(commands('echo "a\nb" c'), [['echo', 'a\nb', 'c']])
        self.assertEqual(commands('echo a \\\n  b'), [['echo', 'a', 'b']])

    def test_a_heredoc_body_is_skipped(self):
        text = "cat > f <<'EOF'\nreport_skeleton.py it's here\nEOF\nnext x"
        self.assertEqual(commands(text), [['cat', '>', 'f', '<<', 'EOF'], ['next', 'x']])
        self.assertEqual(commands('cat <<-"END"\n\tbody\n\tEND\nafter'), [['cat', '<<', '-END'], ['after']])
        self.assertEqual(commands('cat <<<"here string"; b'), [['cat', '<<<', 'here string'], ['b']])

    def test_a_shift_inside_an_arithmetic_is_not_a_heredoc(self):
        self.assertEqual(commands('echo $((1<<4))\ngit commit --no-verify'),
                         [['echo', '$'], ['1', '<<', '4'], ['git', 'commit', '--no-verify']])
        self.assertEqual(commands('((i<<=2))\nnext x'), [['i', '<<', '=2'], ['next', 'x']])
        self.assertEqual(commands('echo $(( (1<<4) + 1 ))\nnext x'),
                         [['echo', '$'], ['1', '<<', '4'], ['+', '1'], ['next', 'x']])
        cmds = commands('x=$((1<<2)); cat <<EOF\nbody\nEOF\nnext x')
        self.assertEqual(cmds[-2:], [['cat', '<<', 'EOF'], ['next', 'x']])

    def test_an_unbalanced_quote_in_a_heredoc_gives_only_the_command_before_it(self):
        self.assertEqual(commands("cat > f <<'EOF'\nreport_skeleton.py it's\n"), [['cat', '>', 'f', '<<', 'EOF']])
        self.assertEqual(commands('cat > f <<EOF "x\nreport_skeleton.py y\nEOF'), [['cat', '>', 'f']])
        self.assertEqual(commands("echo 'open"), [])

    def test_a_comment_ends_at_its_line(self):
        self.assertEqual(commands("git status # don't\ngit push"), [['git', 'status'], ['git', 'push']])
        self.assertEqual(commands('# only a comment\na;# x\nb'), [['a'], ['b']])
        self.assertEqual(commands('echo a#b http://h/p#frag'), [['echo', 'a#b', 'http://h/p#frag']])
        self.assertEqual(commands('echo "x # y" \'#z\''), [['echo', 'x # y', '#z']])

    def test_redirections_stay_words(self):
        self.assertEqual(commands('a 2>&1 | b >out'), [['a', '2', '>&', '1'], ['b', '>', 'out']])

    def test_a_substitution_is_split_at_its_parentheses(self):
        self.assertEqual(commands('out=$(bash x.sh a)'), [['out=$'], ['bash', 'x.sh', 'a']])

    def test_empty_and_non_string(self):
        self.assertEqual(commands(''), [])
        self.assertEqual(commands(' ;; \n'), [])
        self.assertEqual(commands(None), [])
        self.assertEqual(commands(['a']), [])


if __name__ == '__main__':
    unittest.main()
