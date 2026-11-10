classdef Animal
  % Animal base class.
  properties
    name
  end
  methods
    function obj = Animal(n)
      obj.name = n;
    end
    function speak(obj)
      disp(obj.name);
    end
  end
end
