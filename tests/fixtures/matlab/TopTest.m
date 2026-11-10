classdef TopTest < matlab.unittest.TestCase
  methods (Test)
    function testTop(testCase)
      testCase.verifyEqual(top(1), 3);
    end
  end
end
