// Runs Felix's own CmpMaker / strip_tags / Distance code over a JSON list of cases.
// Usage: felixref.exe <in.json> <out.json>
// Input:  [{"a": [units], "b": [units], "case", "width", "hira", "min_score"}, ...]
//         a and b are UTF-16 code units, so lone surrogates and NULs survive the trip.
// Output: one object per case, in order: {"na", "nb", "score", "subscore", "edist0", "error"}
//   na/nb    = CmpMaker(width, hira, case).make_cmp(a / b), as \uXXXX code units
//   score    = Distance(min_score).edist_score(na, nb)
//   subscore = the same Distance object's subdist_score(na, nb)   (entry = a, query = b)
//   edist0   = Distance(0.0).edist(na, nb), the plain Levenshtein distance
//   error    = the std::exception message if Felix threw, else ""
#include "StdAfx.h"
#include "distance.h"
#include "segment.h"  // copied from Felix\segment.h by build.bat
#include <boost/json/src.hpp>
#include <fstream>
#include <sstream>
#include <cstdio>

namespace json = boost::json;

static std::wstring from_units(const json::value &v)
{
	std::wstring w;
	for (const auto &u : v.as_array())
	{
		w += static_cast<wchar_t>(u.to_number<unsigned>());
	}
	return w;
}

static std::string esc(const std::wstring &w)
{
	std::string out = "\"";
	char buf[8];
	for (wchar_t c : w)
	{
		sprintf(buf, "\\u%04x", (unsigned)c);
		out += buf;
	}
	return out + "\"";
}

static std::string esc_ascii(const std::string &s)
{
	std::string out = "\"";
	for (char c : s)
	{
		if (c == '"' || c == '\\') out += '\\';
		out += (c >= 0x20 && c < 0x7f) ? c : '?';
	}
	return out + "\"";
}

int main(int argc, char **argv)
{
	if (argc != 3)
	{
		fprintf(stderr, "usage: felixref.exe <in.json> <out.json>\n");
		return 2;
	}
	std::ifstream in(argv[1], std::ios::binary);
	std::stringstream ss;
	ss << in.rdbuf();
	json::array cases = json::parse(ss.str()).as_array();
	FILE *out = fopen(argv[2], "wb");
	fprintf(out, "[\n");
	bool first = true;
	for (auto &v : cases)
	{
		json::object &o = v.as_object();
		const std::wstring a = from_units(o["a"]);
		const std::wstring b = from_units(o["b"]);
		// CmpMaker's constructor order is (width, hira, case).
		CmpMaker maker(o["width"].as_bool(), o["hira"].as_bool(), o["case"].as_bool());
		const double m = o["min_score"].to_number<double>();
		std::wstring na, nb;
		std::string err;
		double score = -1, sub = -1, edist0 = -1;
		try
		{
			na = maker.make_cmp(a);
			nb = maker.make_cmp(b);
			Distance d(m);
			score = d.edist_score(na, nb);
			sub = d.subdist_score(na, nb);
			Distance d0(0.0);
			edist0 = (double)d0.edist(na, nb);
		}
		catch (std::exception &e)
		{
			err = e.what();
		}
		fprintf(out, "%s{\"na\":%s,\"nb\":%s,\"score\":%.17g,\"subscore\":%.17g,\"edist0\":%.17g,\"error\":%s}",
			first ? "" : ",\n", esc(na).c_str(), esc(nb).c_str(), score, sub, edist0, esc_ascii(err).c_str());
		first = false;
	}
	fprintf(out, "\n]\n");
	fclose(out);
	return 0;
}
