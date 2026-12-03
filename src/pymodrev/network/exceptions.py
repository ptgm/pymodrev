"""
This module defines custom exception classes for the pyModRev system.
"""

class PyModRevError(Exception):
    """Base class for exceptions in this module."""
    pass

class NetworkError(PyModRevError):
    """Exception raised for errors related to network structure."""
    pass

class EdgeNotFoundError(NetworkError):
    """Exception raised when an edge is not found in the network."""
    pass

class ParseError(PyModRevError):
    """Exception raised for errors during network or observation file parsing."""
    pass

class SolverError(PyModRevError):
    """Exception raised when the ASP solver encounters an error or impossibility."""
    pass

class ConfigurationError(PyModRevError, ValueError):
    """Exception raised for invalid configurations or command-line arguments."""
    pass

class ValidationError(PyModRevError, ValueError):
    """Exception raised when the data given to the API is not valid."""
    pass

class UnknownNodeError(ValidationError):
    """Exception raised when an observation or option names a node that is not in the model."""
    pass

class OutputExistsError(PyModRevError):
    """Exception raised when an output file already exists and may not be overwritten."""
    pass
