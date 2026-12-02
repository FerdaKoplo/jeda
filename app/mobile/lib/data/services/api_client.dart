/// HTTP API client boilerplate for communicating with the JEDA Flask backend.
///
/// TODO: Implement JWT interceptor and REST helper methods.
class ApiClient {
  const ApiClient({required this.baseUrl});

  final String baseUrl;
}
