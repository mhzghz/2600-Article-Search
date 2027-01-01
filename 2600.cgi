#!/usr/bin/perl

# GBPPR Total Information Awareness // GBPPR Advanced Development Projects
# www.gbppr.net
#
## This file Copyright 2026 <contact@gbppr.net> under the GPL.
## NO WARRANTY.  Please send bug reports / patches. | Human + AI (Gemini)

use strict;
use warnings;
use CGI;
use FindBin qw($Bin);
use File::Glob qw(bsd_glob);

$CGI::POST_MAX = 4096; # Cap POST size (must be set before CGI->new)
my $q = CGI->new;

print $q->header(-type => 'text/html', -charset => 'utf-8');

# Read & sanitize parameters (works for both GET and POST)
my $search = $q->param('search') // '';
my $case   = $q->param('case')   // 'NO';
my $line   = $q->param('line')   // 'YES';
my $wrap   = $q->param('wrap')   // '240';

$search =~ s/[\x00-\x1f\x7f]//g; # Strip control chars; grep -F + open('-|') is safe
$case   = ($case eq 'YES') ? 'YES' : 'NO';
$line   = ($line eq 'NO') ? 'NO' : 'YES';
$wrap   =~ tr/0-9//cd;
$wrap   = 240 if $wrap eq '' || $wrap < 40 || $wrap > 1000;

my $notice = '';
if (my $cgi_err = $q->cgi_error) {
    $notice = '<font color="red"><b>REQUEST ERROR: ' . html_escape($cgi_err) . '</b></font><br>';
    $search = 'linux';
} elsif (length($search) <= 1 || length($search) > 50) {
    $notice = '<font color="red"><b>SEARCH TERMS LIMITED TO 2-50 CHARACTERS.</b></font>'
            . '&nbsp;&nbsp;&nbsp;&nbsp;Using <tt>linux</tt> as an example.<br>';
    $search = 'linux';  # default search string
}

my $data_dir = "$Bin/2600";

# Read database date
my $data_date = 'Unknown';
if (open(my $fh, '<', "$data_dir/data-date.txt")) {
    $data_date = <$fh> // 'Unknown';
    chomp $data_date;
    close $fh;
}

sub html_escape {
    my ($s) = @_;
    return '' unless defined $s;
    $s =~ s/&/&amp;/g;
    $s =~ s/</&lt;/g;
    $s =~ s/>/&gt;/g;
    $s =~ s/"/&quot;/g;
    return $s;
}

sub format_line {
    my ($fname, $sep, $content, $term, $case_sensitive, $wrap) = @_;
    my $plain = defined $fname ? "$fname$sep$content" : $content;
    my $mask  = defined $fname
        ? ('2' x (length($fname) + length($sep))) . ('0' x length($content))
        : ('0' x length($content));

    if (defined $term && length($term) && ($sep // '') eq ':') {
        my $prefix_len = defined $fname ? length($fname) + length($sep) : 0;
        my $re = $case_sensitive ? qr/\Q$term\E/ : qr/\Q$term\E/i;
        while ($content =~ /$re/g) {
            substr($mask, $prefix_len + $-[0], $+[0] - $-[0]) = '1' x ($+[0] - $-[0]);
        }
    }

    my @wrapped;
    while (length($plain) > $wrap) {
        my $chunk = substr($plain, 0, $wrap);
        my $cut   = ($chunk =~ /^(.*[ \t])/s && length($1) > 1) ? length($1) : $wrap;
        push @wrapped, [ substr($plain, 0, $cut, ''), substr($mask, 0, $cut, '') ];
    }
    push @wrapped, [ $plain, $mask ] if length($plain) || !@wrapped;

    my @html_lines;
    for my $seg (@wrapped) {
        my ($seg_text, $seg_mask) = @$seg;
        my ($out, $pos) = ('', 0);
        while ($seg_mask =~ /((.)\2*)/g) {
            my $len  = length($1);
            my $type = $2;
            my $part = html_escape(substr($seg_text, $pos, $len));
            $pos += $len;
            if    ($type eq '2') { $out .= qq{<font color="purple">$part</font>}; }
            elsif ($type eq '1') { $out .= qq{<font color="red"><b>$part</b></font>}; }
            else                 { $out .= $part; }
        }
        push @html_lines, $out;
    }
    return @html_lines;
}

sub run_search {
    my (%args) = @_;
    my @files = bsd_glob($args{glob});
    return ('<i>No files found.</i>', [], 0) unless @files;

    # Track real filenames so grep -C1 context lines with colons aren't misparsed
    my %valid_files = map { (my $f = $_) =~ s/^\Q$data_dir\E\///; $f => 1 } @files;

    my @cmd = ('/usr/bin/grep', '-F', '-H', '-I', '-m', '25');
    push @cmd, '-i'  if $case eq 'NO';
    push @cmd, '-C1' if $line eq 'YES';
    push @cmd, '--', $search, @files;

    open(my $pipe, '-|', @cmd) or return ("Error running search.", [], 0);

    my (@out_lines, %seen_files);
    my $max_total_lines = 2000;
    my ($truncated, $match_count, $case_sensitive) = (0, 0, $case eq 'YES');

    while (my $row = <$pipe>) {
        if (@out_lines >= $max_total_lines) {
            $truncated = 1;
            last;
        }
        chomp $row;
        $row =~ s/^\Q$data_dir\E\///;

        if ($row ne '--' && $row =~ /^([^:]+):(.*)$/ && $valid_files{$1}) {
            my ($fname, $content) = ($1, $2);
            $seen_files{$fname} = 1;
            $match_count++;
            push @out_lines, format_line($fname, ':', $content, $search, $case_sensitive, $wrap);
        }
        elsif ($line eq 'YES' && $row =~ /^([^-]+)-(.*)$/ && $valid_files{$1}) {
            my ($fname, $content) = ($1, $2);
            push @out_lines, format_line($fname, '-', $content, undef, 0, $wrap);
        }
        else {
            push @out_lines, format_line(undef, undef, $row, undef, 0, $wrap);
        }
    }
    close $pipe;

    push @out_lines, "\n<i>...results truncated at $max_total_lines lines; try a more specific search term.</i>"
        if $truncated;

    my $html = @out_lines ? join("\n", @out_lines) : '<i>No matches found.</i>';
    return ($html, [ sort keys %seen_files ], $match_count);
}

sub lookup_list {
    my ($list_file, $ids_ref, $exclude_re) = @_;
    my %seen_id;
    my @ids = grep { defined && length($_) >= 6 && !$seen_id{$_}++ } @$ids_ref;
    return () unless @ids;

    my $alternation = join '|', map { quotemeta } @ids;
    my $id_re       = qr/($alternation)/;

    my @matches;
    if (open(my $fh, '<', $list_file)) {
        while (my $entry = <$fh>) {
            chomp $entry;
            next if defined $exclude_re && $entry =~ $exclude_re;
            push @matches, [$1, $entry] if $entry =~ $id_re;
        }
        close $fh;
    }
    return @matches;
}

my $esc_search = html_escape($search);
my $esc_date   = html_escape($data_date);

my $case_yes = ($case eq 'YES') ? ' selected' : '';
my $case_no  = ($case eq 'NO')  ? ' selected' : '';
my $line_yes = ($line eq 'YES') ? ' selected' : '';
my $line_no  = ($line eq 'NO')  ? ' selected' : '';
my @wrap_opts = (160, 180, 200, 220, 240, 260, 280, 300, 600);
unshift @wrap_opts, $wrap unless grep { $_ == $wrap } @wrap_opts;
my $wrap_options = join '', map { my $s = ($_ == $wrap) ? ' selected' : ''; "<option value=\"$_\"$s>$_</option>" } @wrap_opts;

print <<"HTML";
<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head>
  <title>Search Results</title>
  <meta http-equiv="Content-Type" content="text/html; charset=utf-8">
</head>
<body bgcolor="#D3D3D3" text="#000000" link="blue">
<font face="Helvetica">
<center><h1>Search Results</h1></center>
<blockquote>
  $notice
  <form method="GET" action="">
    <b>Search:</b> <input type="text" name="search" value="$esc_search" size="30" maxlength="50">
    <b>Case Sensitive:</b>
    <select name="case"><option value="NO"$case_no>No</option><option value="YES"$case_yes>Yes</option></select>
    <b>Context Lines:</b>
    <select name="line"><option value="NO"$line_no>No</option><option value="YES"$line_yes>Yes</option></select>
    <b>Line Wrap:</b>
    <select name="wrap">$wrap_options</select>
    <input type="submit" value="Search">
  </form>
  <b>Search String:</b> <font color="red"><tt><b>$esc_search</b></tt></font><br>
  <b>Case Sensitive:</b> <font color="green"><tt>$case</tt></font><br>
  <b>Line Wrap:</b> <font color="green"><tt>$wrap</tt></font><br>
  <b>Database Date:</b> <font color="green"><tt>$esc_date</tt></font><br>
  <p><i>This is still kinda experimental and may give weird results if the OCR/WhisperAI didn't turn out right.</i></p>
</blockquote>
HTML

# --- 2600 Magazine ---
my ($mag_html, $mag_files, $mag_hits) = run_search(glob => "$data_dir/2600*");
print section_header('/2600', '2600 Magazine');
print "<p><i>Matches: $mag_hits lines across " . scalar(@$mag_files) . " files.</i></p>\n";
print qq{<table border="3" cellpadding="8"><tr><td bgcolor="#CFCFCF"><pre>\n$mag_html\n</pre></td></tr></table>\n};

# --- Off The Hook ---
my ($oth_html, $oth_files, $oth_hits) = run_search(glob => "$data_dir/Off*");
# Off The Hook: grab YYYY-MM-DD anywhere in the filename and strip dashes
my @oth_ids = map { /(\d{4}-\d{2}-\d{2})/ ? do { (my $d = $1) =~ s/-//g; $d } : () } @$oth_files;
my @oth_meta = lookup_list("$data_dir/audio-list.txt", \@oth_ids);

print section_header('/2600/oth', 'Off The Hook');
print "<p><i>Matches: $oth_hits lines across " . scalar(@$oth_files) . " files.</i></p>\n";
print qq{<table border="3" cellpadding="8"><tr><td bgcolor="#CFCFCF"><pre>\n$oth_html\n</pre>\n};
if (@oth_meta) {
    print "<ul>\n";
    for my $item (@oth_meta) {
        (my $entry = $item->[1]) =~ s{href="transcripts/}{href="/2600/oth/transcripts/}g;
        print "$entry\n";
    }
    print "</ul>\n";
}
print "</td></tr></table>\n";

# --- HOPE ---
my ($hope_html, $hope_files, $hope_hits) = run_search(glob => "$data_dir/HOPE*");
# HOPE: grab field 2 and strip any file extension if present
my @hope_ids = map { my @f = split /\s+/, $_; (my $id = $f[1] // '') =~ s/\.[^.]+$//; $id } @$hope_files;
my @hope_meta = lookup_list("$data_dir/video-list.txt", \@hope_ids, qr/AI Transcript/);

print section_header('/2600/hope', 'Hackers on Planet Earth');
print "<p><i>Matches: $hope_hits lines across " . scalar(@$hope_files) . " files.</i></p>\n";
print qq{<table border="3" cellpadding="8"><tr><td bgcolor="#CFCFCF"><pre>\n$hope_html\n</pre>\n};
if (@hope_meta) {
    print "<ul>\n";
    for my $item (@hope_meta) {
        my ($id, $entry) = @$item;
        my $esc_id = html_escape($id);
        my $tlink  = qq{<tt>YouTube ID <a href="/2600/hope/transcripts/$esc_id.htm" target="_blank">$esc_id</a>:</tt> };
        if ($entry =~ s/^<li>/<li>$tlink/i) {
            print "$entry\n";
        } else {
            print "<li>$tlink$entry</li>\n";
        }
    }
    print "</ul>\n";
}
print "</td></tr></table>\n";

print "<br><br><br><center><b>Search Complete!</b></center></font></body></html>\n";

sub section_header {
    my ($url, $title) = @_;
    return <<"HTML";
<center>
  <hr size="20" align="center" noshade color="#0091C9">
  <p><font size="+4"><a href="$url" target="_blank"><b><i>$title</i></b></a></font></p>
  <hr size="20" align="center" noshade color="#F3CF1D">
</center>
HTML
}
