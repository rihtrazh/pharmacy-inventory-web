from app.documents.models import ScanResult


def code_differences(scans):
    """Use the same comparison for the inventory card and its closing operation."""
    expected = {scan.sgtin for scan in scans if scan.result == ScanResult.EXPECTED}
    observed = {scan.sgtin for scan in scans if scan.result == ScanResult.OBSERVED}
    return sorted(expected - observed), sorted(observed - expected)
